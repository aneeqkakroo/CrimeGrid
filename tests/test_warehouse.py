"""Data quality tests. Run after the pipeline:  python -m pytest -v"""
import duckdb
import pandas as pd
import pytest

from pipeline.config import APP_DATA, DB_PATH
from pipeline.transform import APP_TABLES

CRIME_TYPES = {
    "Anti-social behaviour", "Bicycle theft", "Burglary", "Criminal damage and arson",
    "Drugs", "Other crime", "Other theft", "Possession of weapons", "Public order",
    "Robbery", "Shoplifting", "Theft from the person", "Vehicle crime",
    "Violence and sexual offences",
}


@pytest.fixture(scope="module")
def con():
    if not DB_PATH.exists():
        pytest.skip("No warehouse yet: run  python -m pipeline.run  first")
    connection = duckdb.connect(str(DB_PATH), read_only=True)
    yield connection
    connection.close()


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def test_no_missing_months(con):
    first, last, count = con.execute("""
        SELECT min(strptime(month, '%Y-%m')), max(strptime(month, '%Y-%m')), count(*)
        FROM raw.load_log""").fetchone()
    expected = (last.year - first.year) * 12 + last.month - first.month + 1
    assert count == expected, "a month is missing between the first and last load"


def test_load_log_matches_data(con):
    mismatches = one(con, """
        SELECT count(*) FROM raw.load_log AS log
        JOIN (SELECT month, count(*) AS n FROM raw.street_crimes GROUP BY month) AS data
          USING (month)
        WHERE log.rows <> data.n""")
    assert mismatches == 0


def test_most_forces_reported_every_month(con):
    # 44 files when every force has reported; a few may arrive late
    worst = one(con, "SELECT min(files) FROM raw.load_log")
    assert worst >= 40


def test_crime_types_are_known(con):
    found = {row[0] for row in con.execute(
        "SELECT DISTINCT crime_type FROM staging.crimes").fetchall()}
    assert found == CRIME_TYPES


def test_coordinates_are_in_the_uk(con):
    outside = one(con, """
        SELECT count(*) FROM staging.crimes
        WHERE lat IS NOT NULL AND NOT (lat BETWEEN 49 AND 61 AND lng BETWEEN -9 AND 2)""")
    assert outside == 0


def test_almost_every_area_code_matches_the_lookup(con):
    unmatched = one(con, """
        SELECT count(*) FROM staging.crimes
        WHERE lsoa_code IS NOT NULL
          AND lsoa_code NOT IN (SELECT lsoa_code FROM staging.lsoa_areas)""")
    assert unmatched <= 10


def test_duplicate_crimes_stay_rare(con):
    # The source publishes a few crimes twice in a month (with different outcomes)
    share = one(con, """
        SELECT sum(n - 1) / (SELECT count(*) FROM staging.crimes)
        FROM (SELECT count(*) AS n FROM staging.crimes
              WHERE crime_id IS NOT NULL GROUP BY crime_id, month)""")
    assert share < 0.01


def test_every_level_adds_up_to_the_same_total(con):
    totals = con.execute("""
        SELECT level, sum(crimes) FROM mart.crimes_by_month
        WHERE level <> 'Town or city' GROUP BY level""").fetchall()
    assert len({total for _, total in totals}) == 1, totals


def test_population_covers_every_small_area(con):
    missing = one(con, """
        SELECT count(*) FROM staging.lsoa_areas
        WHERE lsoa_code NOT IN (SELECT lsoa_code FROM ref.population)""")
    assert missing == 0
    total = one(con, "SELECT sum(population) FROM ref.population")
    assert 59_000_000 < total < 60_500_000  # Census 2021: 59.6 million in England and Wales


def test_every_area_has_a_population(con):
    assert one(con, "SELECT count(*) FROM mart.areas WHERE NOT population > 0") == 0


def test_every_area_except_towns_has_a_map_outline(con):
    missing = one(con, """
        SELECT count(*) FROM mart.areas AS a
        ANTI JOIN mart.boundaries AS b USING (level, area_code)
        WHERE a.level <> 'Town or city'""")
    assert missing == 0


def test_outcome_groups_add_up(con):
    grouped = one(con, "SELECT sum(crimes) FROM mart.outcomes_by_month")
    detailed = one(con, """
        SELECT sum(crimes) FROM mart.outcomes WHERE outcome <> 'No outcome recorded'""")
    assert grouped == detailed


def test_at_most_one_force_publishes_no_data(con):
    # Greater Manchester Police publishes nothing to data.police.uk. Another force
    # going missing would make rates and rankings wrong, so stop the refresh.
    missing = [row[0] for row in con.execute(
        "SELECT force FROM staging.forces WHERE NOT has_data").fetchall()]
    assert len(missing) <= 1, missing


@pytest.mark.parametrize("table", APP_TABLES)
def test_app_files_match_the_warehouse(con, table):
    exported = pd.read_parquet(APP_DATA / f"{table}.parquet")
    assert len(exported) == one(con, f"SELECT count(*) FROM mart.{table}")