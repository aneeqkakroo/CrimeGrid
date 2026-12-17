"""Step 2: link each police neighbourhood to ward, town, district, county and region.

Police neighbourhoods do not follow ward lines, so we measure how much of each
neighbourhood falls in each ward. Wards nest exactly inside districts, counties
and regions, so those overlaps can be added up to any higher level.

Outputs (in data/):
  neighbourhoods.parquet       one row per neighbourhood, with polygon
  neighbourhoods.csv           same table without the polygon
  neighbourhood_ward.csv       every neighbourhood/ward overlap and its share
  by_<level>.parquet           neighbourhood polygons merged to each level; leaves out
                               neighbourhoods that are not mostly inside one area

All shares are of the neighbourhood's land, because some coastal ones include sea.
"""
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

DATA = Path(__file__).parent / "data"
RAW = DATA / "raw"
ONS = "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services"
BNG = 27700   # British National Grid: units are metres, so areas are real
MIN_SHARE = 0.01    # ignore overlaps under 1% of both areas: just boundary lines not matching
MERGE_SHARE = 0.5   # only merge a neighbourhood into an area holding at least half of it

LAYERS = {
    "wards": "WD_MAY_2026_UK_BGC",
    "towns": "main_ONS_BUA_2024_EW_V2",  # "built-up areas"; England and Wales only
    "lookup": "WD26_LAD26_CTYUA26_RGN26_CTRY26_UK_LU",
}
KEY = ["force_id", "neighbourhood_id"]


def ons(name):
    """Download a whole ONS layer, page by page, and keep a local copy."""
    path = RAW / f"ons_{name}.json"
    if not path.exists():
        url = f"{ONS}/{LAYERS[name]}/FeatureServer/0/query"
        is_table = name == "lookup"
        common = {"where": "1=1", "outFields": "*"}
        total = requests.get(url, params={"where": "1=1", "returnCountOnly": "true", "f": "json"},
                             timeout=60).json()["count"]
        features = []
        while len(features) < total:
            r = requests.get(url, timeout=180, params={
                **common, "f": "json" if is_table else "geojson",
                "resultOffset": len(features), "resultRecordCount": 1000 if is_table else 500})
            r.raise_for_status()
            page = r.json().get("features")
            if not page:
                raise RuntimeError(f"{name}: got {len(features)} of {total}")
            features += page
        path.write_text(json.dumps(features))
    features = json.loads(path.read_text())
    if name == "lookup":
        return pd.DataFrame([f["attributes"] for f in features])
    gdf = gpd.GeoDataFrame.from_features(features, crs=4326).to_crs(BNG)
    gdf["geometry"] = gdf.geometry.make_valid()
    return gdf


def to_polygon(points):
    """Turn a list of points into a clean polygon (None if there aren't enough)."""
    if len(points) < 4:
        return None
    shape = make_valid(Polygon(points))  # repairs outlines that cross themselves
    parts = [g for g in getattr(shape, "geoms", [shape]) if isinstance(g, (Polygon, MultiPolygon))]
    return unary_union(parts) if parts else None


def load_neighbourhoods():
    rows = [json.loads(line) for line in (RAW / "boundaries.jsonl").open()]
    shapes = [to_polygon(r.pop("points")) for r in rows]
    gdf = gpd.GeoDataFrame(rows, geometry=shapes, crs=4326).to_crs(BNG)
    gdf["area_km2"] = (gdf.area / 1e6).round(3)
    return gdf


def overlaps(hoods, areas, columns):
    """Every neighbourhood/area pair that overlaps, and the size of the overlap."""
    has_shape = hoods[hoods.geometry.notna()]
    out = gpd.overlay(has_shape[KEY + ["geometry"]], areas[columns + ["geometry"]],
                      how="intersection", keep_geom_type=True)
    out["overlap_km2"] = out.area / 1e6
    # How much of the ward/town this is. Keeps small town wards inside huge rural neighbourhoods
    sizes = areas.set_index(columns[0]).area / 1e6
    out["share_of_area"] = out["overlap_km2"] / out[columns[0]].map(sizes)
    return pd.DataFrame(out[KEY + columns + ["overlap_km2", "share_of_area"]])


def add_share(pairs, land):
    """Turn overlap sizes into shares of each neighbourhood's land area."""
    pairs = pairs.merge(land, on=KEY)
    # Town outlines are drawn on a grid and can poke past the coast, so cap at 100%
    pairs["share"] = (pairs["overlap_km2"] / pairs["land_km2"]).clip(upper=1)
    keep = (pairs["share"] >= MIN_SHARE) | (pairs["share_of_area"] >= MIN_SHARE)
    return pairs[keep].drop(columns="land_km2")


def biggest(pairs, columns, label):
    """For each neighbourhood, the area covering the most of it."""
    sums = pairs.groupby(KEY + columns, as_index=False, dropna=False)["share"].sum()
    top = sums.sort_values("share", ascending=False).drop_duplicates(KEY)
    return top.rename(columns={"share": f"{label}_share"}).round({f"{label}_share": 3})


def main():
    hoods = load_neighbourhoods()
    print("neighbourhoods:", len(hoods), "| without a polygon:", hoods.geometry.isna().sum())

    lookup = ons("lookup").rename(columns={
        "WD26CD": "ward_code", "WD26NM": "ward",
        "LAD26CD": "district_code", "LAD26NM": "district",
        "CTYUA26CD": "county_code", "CTYUA26NM": "county",
        "RGN26NM": "region", "CTRY26NM": "country"})
    # Only England has regions; use the country name for Wales, Scotland and NI
    lookup["region"] = lookup["region"].where(lookup["country"] == "England", lookup["country"])
    names = ["ward_code", "ward", "district_code", "district", "county_code", "county", "region", "country"]

    wards = ons("wards").rename(columns={"WD26CD": "ward_code"})
    by_ward = overlaps(hoods, wards, ["ward_code"]).merge(
        lookup[names], on="ward_code", how="left", validate="many_to_one")
    # Wards stop at the coast and cover all land, so together they give the land area
    land = by_ward.groupby(KEY)["overlap_km2"].sum().rename("land_km2").reset_index()
    by_ward = add_share(by_ward, land)

    towns = ons("towns").rename(columns={"BUA24CD": "town_code", "BUA24NM": "town"})
    by_town = add_share(overlaps(hoods, towns, ["town_code", "town"]), land)

    table = hoods.merge(land.round({"land_km2": 3}), on=KEY, how="left")
    for pairs, columns, label in [
        (by_ward, ["ward_code", "ward"], "ward"),
        (by_town, ["town_code", "town"], "town"),
        (by_ward, ["district_code", "district"], "district"),
        (by_ward, ["county_code", "county"], "county"),
        (by_ward, ["region", "country"], "region"),
    ]:
        table = table.merge(biggest(pairs, columns, label), on=KEY, how="left", validate="one_to_one")
    counts = by_ward.groupby(KEY).size().rename("wards_touched").reset_index()
    table = table.merge(counts, on=KEY, how="left")
    table["wards_touched"] = table["wards_touched"].astype("Int64")

    by_ward.round({"share": 4, "share_of_area": 4, "overlap_km2": 4}).rename(
        columns={"share": "share_of_neighbourhood", "share_of_area": "share_of_ward"}).to_csv(DATA / "neighbourhood_ward.csv", index=False)
    table.drop(columns="geometry").to_csv(DATA / "neighbourhoods.csv", index=False)
    table.to_crs(4326).to_parquet(DATA / "neighbourhoods.parquet")

    for level, keys in {
        "ward": ["ward_code", "ward"], "town": ["town_code", "town"],
        "district": ["district_code", "district"], "county": ["county_code", "county"],
        "region": ["region"],
    }.items():
        known = table[table[f"{level}_share"] >= MERGE_SHARE]
        merged = known[keys + ["geometry"]].dissolve(by=keys, as_index=False)
        sizes = known.groupby(keys).size().rename("neighbourhoods").reset_index()
        merged = merged.merge(sizes, on=keys)
        merged.to_crs(4326).to_parquet(DATA / f"by_{level}.parquet")
        print(f"{level}: {len(merged)} areas from {len(known)} of {len(table)} neighbourhoods")


if __name__ == "__main__":
    main()
