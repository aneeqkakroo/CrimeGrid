"""Step 1: download every police neighbourhood boundary from data.police.uk.

Output: data/raw/boundaries.jsonl, one neighbourhood per line.
Safe to stop and re-run: anything already saved is skipped.
"""
import json
import time
from pathlib import Path

import requests

BASE = "https://data.police.uk/api"
OUT = Path(__file__).parent / "data" / "raw" / "boundaries.jsonl"
PAUSE = 0.12  # seconds between calls, to stay under the rate limit

session = requests.Session()


def get(path, tries=8):
    """GET some JSON. Wait and retry if rate limited (429) or the server has a problem."""
    for attempt in range(tries):
        time.sleep(PAUSE)
        try:
            r = session.get(f"{BASE}/{path}", timeout=30)
        except (requests.ConnectionError, requests.Timeout):
            r = None
        if r is not None and r.status_code == 200:
            return r.json()
        if r is not None and r.status_code == 404:
            return None  # the API has nothing here; retrying won't help
        time.sleep(min(2 ** attempt, 30))  # 1s, 2s, 4s, 8s ...
    raise RuntimeError(f"Gave up on {path}")


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        with OUT.open() as f:
            done = {(row["force_id"], row["neighbourhood_id"]) for row in map(json.loads, f)}

    with OUT.open("a") as f:
        for force in get("forces"):
            hoods = get(f"{force['id']}/neighbourhoods") or []
            print(f"{force['name']}: {len(hoods)} neighbourhoods", flush=True)
            for hood in hoods:
                # IDs are only unique within a force, so the key is (force, id)
                if (force["id"], hood["id"]) in done:
                    continue
                points = get(f"{force['id']}/{requests.utils.quote(hood['id'], safe='')}/boundary")
                f.write(json.dumps({
                    "force_id": force["id"],
                    "force_name": force["name"],
                    "neighbourhood_id": hood["id"],
                    "neighbourhood_name": hood["name"],
                    # GIS tools expect (longitude, latitude), in that order
                    "points": [(float(p["longitude"]), float(p["latitude"])) for p in points or []],
                }) + "\n")
                f.flush()
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
