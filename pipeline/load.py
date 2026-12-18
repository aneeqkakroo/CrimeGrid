"""Load: put raw data into the DuckDB warehouse, exactly as it arrived."""
import duckdb

from pipeline.config import DB_PATH

# Every column is kept as text in the raw layer, so a badly formatted value
# can never make a load fail. Types are fixed later, in staging.
RAW_COLUMNS = {
    "crime_id": "VARCHAR", "month": "VARCHAR", "reported_by": "VARCHAR",
    "falls_within": "VARCHAR", "longitude": "VARCHAR", "latitude": "VARCHAR",
    "location": "VARCHAR", "lsoa_code": "VARCHAR", "lsoa_name": "VARCHAR",
    "crime_type": "VARCHAR", "last_outcome": "VARCHAR", "context": "VARCHAR",
}


def connect(path=DB_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    for schema in ["raw", "ref", "staging", "mart"]:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    columns = ", ".join(f"{name} {kind}" for name, kind in RAW_COLUMNS.items())
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS raw.street_crimes (
            {columns}, source_file VARCHAR, loaded_at TIMESTAMP)""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.load_log (
            month VARCHAR PRIMARY KEY, files INTEGER, rows BIGINT, loaded_at TIMESTAMP)""")
    return con


def loaded_months(con):
    return {row[0] for row in con.execute("SELECT month FROM raw.load_log").fetchall()}


def load_month(con, month, csv_paths):
    """Load one month. Safe to repeat: the month is replaced, never duplicated."""
    files = [str(path) for path in csv_paths]
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute("DELETE FROM raw.street_crimes WHERE month = ?", [month])
        con.execute("""
            INSERT INTO raw.street_crimes
            SELECT * EXCLUDE (filename), parse_filename(filename) AS source_file,
                   now() AS loaded_at
            FROM read_csv(?, header = true, columns = ?, filename = true,
                          delim = ',', quote = '"', escape = '"')
        """, [files, RAW_COLUMNS])
        rows = con.execute("SELECT count(*) FROM raw.street_crimes WHERE month = ?",
                           [month]).fetchone()[0]
        con.execute("INSERT OR REPLACE INTO raw.load_log VALUES (?, ?, ?, now())",
                    [month, len(files), rows])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")  # leave the warehouse exactly as it was
        raise
    return rows


def load_lookup(con, name, table):
    """Replace a reference table with a fresh copy from the ONS."""
    con.register("incoming", table)
    con.execute(f"CREATE OR REPLACE TABLE ref.{name} AS SELECT * FROM incoming")
    con.unregister("incoming")