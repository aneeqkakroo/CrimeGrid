"""Run the whole pipeline:  python -m pipeline.run

Loads every month in the latest police archive that the warehouse doesn't
have yet, plus the most recent months again (forces sometimes send data late),
then rebuilds the SQL models and the app's tables.

Options:
  --max-months N     load at most N new months (useful for a quick test)
  --refresh-lookups  download the reference tables (lookups, population, boundaries) again
"""
import argparse
import tempfile
import time

from pipeline import extract, load, transform
from pipeline.config import ONS_LOOKUPS, RELOAD_RECENT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-months", type=int)
    parser.add_argument("--refresh-lookups", action="store_true")
    args = parser.parse_args()

    con = load.connect()

    existing = {row[0] for row in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'ref'").fetchall()}
    # Reference tables: area lookups, population and map boundaries
    reference = {name: (lambda layer=layer: extract.ons_table(layer))
                 for name, layer in ONS_LOOKUPS.items()}
    reference["population"] = extract.population
    reference["boundaries"] = extract.boundaries
    for name, download in reference.items():
        if args.refresh_lookups or name not in existing:
            print(f"Downloading reference table {name}")
            load.load_lookup(con, name, download())

    print("Reading the latest police archive")
    archive = extract.open_archive("latest")
    available = extract.street_files(archive)
    new = set(available) - load.loaded_months(con)
    recent = set(sorted(available)[-RELOAD_RECENT:])
    todo = sorted(new | recent)
    print(f"  archive has {min(available)} to {max(available)}: "
          f"{len(new)} new month(s), reloading {len(todo) - len(new)} recent one(s)")
    if args.max_months:
        todo = todo[-args.max_months:]  # newest first, for quick tests

    for month in todo:
        started = time.time()
        with tempfile.TemporaryDirectory() as folder:
            paths = extract.extract_month(archive, available[month], folder)
            rows = load.load_month(con, month, paths)
        print(f"  loaded {month}: {rows:,} crimes from {len(paths)} files "
              f"in {time.time() - started:.0f}s")

    print("Building SQL models")
    transform.run_sql(con)
    transform.export_for_app(con)
    con.close()
    print("Done")


if __name__ == "__main__":
    main()