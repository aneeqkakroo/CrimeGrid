"""Crime explorer for England and Wales:  streamlit run app.py"""
import duckdb
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Crime in England and Wales", layout="wide")

LEVELS = ["Town or city", "District", "County", "Region", "Country"]
NO_SUSPECT = "Investigation complete; no suspect identified"


@st.cache_resource
def database():
    """An in-memory DuckDB with the app's three tables loaded from Parquet."""
    con = duckdb.connect()
    for table in ["areas", "crimes_by_month", "outcomes"]:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM 'app_data/{table}.parquet'")
    return con


def query(sql, params=()):
    # Each query gets its own cursor: visitors run in separate threads, and one
    # DuckDB connection can only run one query at a time
    return database().cursor().execute(sql, list(params)).df()


# ---- Sidebar: choose an area and a crime type ----
level = st.sidebar.selectbox("Area type", LEVELS, index=1)
areas = query("SELECT area_code, area_name FROM areas WHERE level = ? ORDER BY total_crimes DESC",
              [level])
names = dict(zip(areas["area_code"], areas["area_name"]))
area = st.sidebar.selectbox("Area", areas["area_code"], format_func=names.get,
                            help="Start typing to search")

crime_types = query("SELECT DISTINCT crime_type FROM crimes_by_month ORDER BY 1")["crime_type"]
crime_type = st.sidebar.selectbox("Crime type", ["All crime", *crime_types])

# Every query filters by area; add the crime type unless "All crime" is chosen
where = "level = ? AND area_code = ?"
params = [level, area]
if crime_type != "All crime":
    where += " AND crime_type = ?"
    params.append(crime_type)

monthly = query(f"""
    SELECT month, sum(crimes)::BIGINT AS crimes FROM crimes_by_month
    WHERE {where} GROUP BY month ORDER BY month""", params)
outcomes = query(f"""
    SELECT outcome, sum(crimes)::BIGINT AS crimes FROM outcomes
    WHERE {where} GROUP BY outcome ORDER BY crimes DESC""", params)
first, latest = query("SELECT min(month), max(month) FROM crimes_by_month").iloc[0]

# ---- Page ----
st.title(f"{crime_type} in {names[area]}")
st.caption(f"Police-recorded crime in England and Wales, {first:%B %Y} to {latest:%B %Y}. "
           "Source: data.police.uk, updated monthly.")

if monthly.empty:
    st.info("No crimes of this type were recorded here.")
    st.stop()

# The last 6 months, compared with the same 6 months a year earlier
monthly = monthly.set_index("month")["crimes"]
months = pd.date_range(end=latest, periods=6, freq="MS")
this_year = monthly.reindex(months, fill_value=0).sum()
last_year = monthly.reindex(months - pd.DateOffset(years=1), fill_value=0).sum()
change = f"{this_year / last_year - 1:+.0%} on a year earlier" if last_year else None

# Share with no suspect identified, among crimes that have an outcome recorded
with_outcome = outcomes[outcomes["outcome"] != "No outcome recorded"]
no_suspect = with_outcome.loc[with_outcome["outcome"] == NO_SUSPECT, "crimes"].sum()
no_suspect_share = f"{no_suspect / with_outcome['crimes'].sum():.0%}" if len(with_outcome) else "n/a"

col1, col2, col3 = st.columns(3)
col1.metric("Total crimes", f"{monthly.sum():,}")
col2.metric(f"{months[0]:%b} to {months[-1]:%b %Y}", f"{this_year:,}", change)
col3.metric("No suspect identified", no_suspect_share,
            help="Share of crimes with a recorded outcome. Anti-social behaviour has no outcomes.")

st.subheader("Crimes per month")
st.line_chart(monthly, y_label="Crimes")

st.subheader("Latest outcomes")
st.bar_chart(outcomes.head(8).set_index("outcome")["crimes"], horizontal=True, x_label="Crimes")

st.caption("Towns and cities are ONS built-up areas. Crimes are placed in areas by their "
           "approximate location. Crimes with no location are not included.")