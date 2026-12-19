"""Transform: run the SQL models, then export small tables for the app."""
from pipeline.config import APP_DATA, SQL_DIR

APP_TABLES = ["areas", "crimes_by_month", "outcomes", "outcomes_by_month", "boundaries"]


def run_sql(con):
    for path in sorted(SQL_DIR.glob("*.sql")):
        print(f"  running {path.name}")
        con.execute(path.read_text())


def export_for_app(con):
    APP_DATA.mkdir(exist_ok=True)
    for table in APP_TABLES:
        path = APP_DATA / f"{table}.parquet"
        con.execute(f"COPY mart.{table} TO '{path}' (FORMAT parquet, COMPRESSION zstd)")
        print(f"  exported {path.name} ({path.stat().st_size / 1e6:.1f} MB)")