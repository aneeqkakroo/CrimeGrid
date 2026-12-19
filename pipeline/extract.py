"""Extract: get data from the police archive and the ONS."""
import io
import json
import re
import zipfile
from pathlib import Path

import pandas as pd
import requests

from pipeline.config import ARCHIVE_URL, BOUNDARIES, ONS_URL, POPULATION_URL

session = requests.Session()


class RemoteFile(io.RawIOBase):
    """A file on a web server that Python can read like a local file.

    It asks the server for only the bytes it needs (an HTTP "Range" request),
    so we can read a few files out of a 1.7 GB zip without downloading all of it.
    """

    def __init__(self, url):
        response = session.head(url, allow_redirects=True, timeout=60)
        response.raise_for_status()
        if response.headers.get("Accept-Ranges") != "bytes":
            raise RuntimeError(f"{url} does not support partial downloads")
        self.url = response.url  # the real address, after any redirect
        self.size = int(response.headers["Content-Length"])
        self.position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        start = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.size}[whence]
        self.position = start + offset
        return self.position

    def readinto(self, buffer):
        if self.position >= self.size:
            return 0
        end = min(self.size, self.position + len(buffer)) - 1
        for attempt in range(5):
            try:
                response = session.get(self.url, timeout=120,
                                       headers={"Range": f"bytes={self.position}-{end}"})
                response.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 4:
                    raise
        data = response.content
        buffer[:len(data)] = data
        self.position += len(data)
        return len(data)


def open_archive(name="latest"):
    """Open a police archive zip on the web, without downloading it."""
    remote = io.BufferedReader(RemoteFile(ARCHIVE_URL.format(name=name)), buffer_size=4 * 1024 * 1024)
    return zipfile.ZipFile(remote)


def street_files(archive):
    """Map each month in the archive to its street-level crime CSV files."""
    months = {}
    for name in archive.namelist():
        match = re.fullmatch(r"(\d{4}-\d{2})/\1-[a-z-]+-street\.csv", name)
        if match:
            months.setdefault(match.group(1), []).append(name)
    return months


def extract_month(archive, files, folder):
    """Copy one month's CSV files out of the archive into a local folder."""
    paths = []
    for name in files:
        path = Path(folder) / Path(name).name
        path.write_bytes(archive.read(name))
        paths.append(path)
    return paths


def ons_table(name):
    """Download a whole ONS lookup table, page by page."""
    url = ONS_URL.format(name=name)
    total = session.get(url, params={"where": "1=1", "returnCountOnly": "true", "f": "json"},
                        timeout=60).json()["count"]
    rows = []
    while len(rows) < total:
        response = session.get(url, timeout=120, params={
            "where": "1=1", "outFields": "*", "f": "json",
            "resultOffset": len(rows), "resultRecordCount": 1000})
        response.raise_for_status()
        page = response.json().get("features")
        if not page:
            raise RuntimeError(f"{name}: stopped at {len(rows)} of {total} rows")
        rows += [feature["attributes"] for feature in page]
    return pd.DataFrame(rows).drop(columns="ObjectId", errors="ignore")

def population():
    """Census 2021 usual residents of every small area (LSOA) in England and Wales."""
    pages = []
    while True:
        response = session.get(POPULATION_URL, timeout=120, params={
            "date": "latest", "geography": "TYPE151",      # TYPE151 = LSOA 2021
            "c2021_restype_3": 0, "measures": 20100,       # all residents, as a count
            "select": "geography_code,obs_value",
            "RecordOffset": sum(len(page) for page in pages)})
        response.raise_for_status()
        page = pd.read_csv(io.StringIO(response.text))
        if page.empty:
            break
        pages.append(page)
    table = pd.concat(pages, ignore_index=True)
    table.columns = ["lsoa_code", "population"]
    return table


def boundaries():
    """Area outlines for the map, one row per area, as GeoJSON text."""
    rows = []
    for level, (layer, code_column) in BOUNDARIES.items():
        response = session.get(ONS_URL.format(name=layer), timeout=120, params={
            "where": "1=1", "outFields": code_column, "f": "geojson",
            "outSR": 4326, "geometryPrecision": 4,          # 4 decimals is about 10 metres
            "resultRecordCount": 2000})
        response.raise_for_status()
        features = response.json()["features"]
        if len(features) >= 2000:
            raise RuntimeError(f"{layer}: more areas than one page holds")
        rows += [{"layer": level, "area_code": feature["properties"][code_column],
                  "geometry": json.dumps(feature["geometry"], separators=(",", ":"))}
                 for feature in features]
    return pd.DataFrame(rows).sort_values(["layer", "area_code"], ignore_index=True)
