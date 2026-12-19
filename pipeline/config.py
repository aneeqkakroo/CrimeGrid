"""Settings shared by every part of the pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "warehouse.duckdb"   # the warehouse (not in Git)
APP_DATA = ROOT / "app_data"                   # small tables for the app (in Git)
SQL_DIR = ROOT / "sql"

# Each monthly zip holds the latest 36 months for every force in England, Wales and NI
ARCHIVE_URL = "https://data.police.uk/data/archive/{name}.zip"

# Forces sometimes send a month's data late, so the newest months are reloaded every run
RELOAD_RECENT = 3

# ONS lookups: small area (LSOA) -> ward, district, county, region, town, police force
ONS_URL = "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/{name}/FeatureServer/0/query"
ONS_LOOKUPS = {
    "lsoa_to_ward": "LSOA21_WD26_LAD26_EW_LU",
    "lsoa_to_town": "LSOA21_BUA22_LAD22_RGN22_EW_LU_v2",
    "ward_to_region": "WD26_LAD26_CTYUA26_RGN26_CTRY26_UK_LU",
    "district_to_force": "LAD26_CSP26_PFA26_EW_LU",
}
# Census 2021 population of every small area (LSOA), from the ONS Nomis API
POPULATION_URL = "https://www.nomisweb.co.uk/api/v01/dataset/NM_2021_1.data.csv"

# Area boundaries for the map: ultra-generalised (BUC) shapes, small enough for a browser.
# level -> (ONS layer, its area code column)
BOUNDARIES = {
    "District": ("Local_Authority_Districts_May_2026_Boundaries_UK_BUC", "LAD26CD"),
    "County": ("Counties_and_Unitary_Authorities_December_2025_Boundaries_UK_BUC", "CTYUA25CD"),
    "Region": ("Regions_December_2025_Boundaries_EN_BUC", "RGN25CD"),
    "Country": ("Countries_December_2025_Boundaries_UK_BUC", "CTRY25CD"),
}
