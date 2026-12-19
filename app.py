"""Crime explorer for England and Wales:  streamlit run app.py"""
import json
from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Crime in England and Wales", layout="wide")

LEVELS = ["Town or city", "District", "County", "Region", "Country"]
TABLES = ["areas", "crimes_by_month", "outcomes", "outcomes_by_month", "boundaries"]
NO_SUSPECT = "Investigation complete; no suspect identified"
MIN_POPULATION = 10_000  # smaller places are left out of rankings: a few crimes swing their rates
HIGHLIGHT, OTHER, NO_DATA = "#e4572e", "#9db4c0", "#5c6370"
ORANGES = ["#fff5eb", "#fee6ce", "#fdd0a2", "#fdae6b", "#fd8d3c", "#e6550d", "#a63603"]
OUTCOME_COLOURS = {  # from the best result for the victim to the least known
    "Charged": "#2a9d8f", "Other action taken": "#8ab17d",
    "Suspect found, not prosecuted": "#e9c46a", "No suspect identified": "#e76f51",
    "Under investigation": "#8d99ae", "Status unavailable": "#5c6370",
}


@st.cache_resource
def load_database(version):
    """An in-memory DuckDB with the app's tables loaded from Parquet.

    `version` is the files' modification times: when the weekly refresh replaces
    them, the version changes and the tables are loaded again.
    """
    con = duckdb.connect()
    for table in TABLES:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM 'app_data/{table}.parquet'")
    return con


def database():
    return load_database(tuple(Path(f"app_data/{table}.parquet").stat().st_mtime_ns
                               for table in TABLES))


def query(sql, params=()):
    # Each query gets its own cursor: visitors run in separate threads, and one
    # DuckDB connection can only run one query at a time
    return database().cursor().execute(sql, list(params)).df()


def per_1000(crimes, population):
    return 1000 * crimes / population if population else float("nan")


def change_text(ratio, against):
    """A change such as 0.12 as "+12% vs ...", or "Same as ..." when it rounds to 0%."""
    return f"Same as {against}" if abs(ratio) < 0.005 else f"{ratio:+.0%} vs {against}"


# ---- Sidebar: choose an area, a crime type and optionally a second area ----
level = st.sidebar.selectbox("Area type", LEVELS, index=1)
areas = query("""SELECT area_code, area_name, population, population_with_data,
                        forces_without_data
                 FROM areas WHERE level = ? ORDER BY total_crimes DESC""", [level])
names = dict(zip(areas["area_code"], areas["area_name"]))
# Rates use only the residents whose police force publishes data
population = dict(zip(areas["area_code"], areas["population_with_data"]))
area = st.sidebar.selectbox("Area", areas["area_code"], format_func=names.get,
                            help="Start typing to search")

crime_types = query("SELECT DISTINCT crime_type FROM crimes_by_month ORDER BY 1")["crime_type"]
crime_type = st.sidebar.selectbox("Crime type", ["All crime", *crime_types])

compare = st.sidebar.selectbox(
    "Compare with", [None, *[code for code in areas["area_code"] if code != area]],
    format_func=lambda code: "No comparison" if code is None else names[code],
    help="Another area of the same type, compared per resident")

# Crime type filter, added to queries unless "All crime" is chosen
type_filter, type_params = "", []
if crime_type != "All crime":
    type_filter, type_params = "AND crime_type = ?", [crime_type]

first, latest = query("SELECT min(month), max(month) FROM crimes_by_month").iloc[0]
year_start = latest - pd.DateOffset(months=11)  # the latest 12 months
places = [area] + ([compare] if compare else [])
rated = [code for code in places if population[code]]  # places with data to work out a rate


def monthly_crimes(code):
    rows = query(f"""
        SELECT month, sum(crimes)::BIGINT AS crimes FROM crimes_by_month
        WHERE level = ? AND area_code = ? {type_filter}
        GROUP BY month ORDER BY month""", [level, code, *type_params])
    all_months = pd.date_range(first, latest, freq="MS")
    return rows.set_index("month")["crimes"].reindex(all_months, fill_value=0)


@st.cache_data
def last_year_rates(level, crime_type):
    """Crimes in the latest 12 months per 1,000 residents, for every area at a level."""
    crime_filter = "" if crime_type == "All crime" else "AND c.crime_type = ?"
    extra = [] if crime_type == "All crime" else [crime_type]
    return query(f"""
        SELECT a.area_code, a.area_name, a.population_with_data AS population,
               coalesce(sum(c.crimes), 0)::BIGINT AS crimes,
               1000.0 * coalesce(sum(c.crimes), 0) / NULLIF(a.population_with_data, 0) AS rate
        FROM areas AS a
        LEFT JOIN crimes_by_month AS c
          ON c.level = a.level AND c.area_code = a.area_code
         AND c.month >= ? {crime_filter}
        WHERE a.level = ?
        GROUP BY a.area_code, a.area_name, a.population_with_data""",
                 [year_start, *extra, level])


monthly = monthly_crimes(area)
outcomes = query(f"""
    SELECT outcome, sum(crimes)::BIGINT AS crimes FROM outcomes
    WHERE level = ? AND area_code = ? {type_filter}
    GROUP BY outcome ORDER BY crimes DESC""", [level, area, *type_params])
rates = last_year_rates(level, crime_type)
country = last_year_rates("Country", crime_type)
national_rate = per_1000(country["crimes"].sum(), country["population"].sum())

# ---- Page ----
st.title(f"{crime_type} in {names[area]}")
st.caption(f"Police-recorded crime in England and Wales, {first:%B %Y} to {latest:%B %Y}. "
           "Source: data.police.uk, updated monthly. Population: Census 2021.")

# Warn when part of the area is policed by a force that publishes no data
chosen = areas.set_index("area_code").loc[area]
if pd.notna(chosen["forces_without_data"]):
    missing = 1 - chosen["population_with_data"] / chosen["population"]
    st.warning(f"{missing:.0%} of people here live in the {chosen['forces_without_data']} "
               "police force area, which publishes no crime data to data.police.uk. "
               "Crime counts here are far too low"
               + (", so rates, rankings and the map leave this area out."
                  if missing > 0.995 else ". Rates use only the rest of the area."))

if monthly.sum() == 0:
    st.info("No crimes of this type were recorded here.")
    st.stop()

# The last 6 months, compared with the same 6 months a year earlier
months = pd.date_range(end=latest, periods=6, freq="MS")
this_year = monthly.reindex(months, fill_value=0).sum()
last_year = monthly.reindex(months - pd.DateOffset(years=1), fill_value=0).sum()
change = change_text(this_year / last_year - 1, "a year earlier") if last_year else None

# Crimes per 1,000 residents over the latest 12 months, against England and Wales
rate = per_1000(monthly[monthly.index >= year_start].sum(), population[area])
vs_national = change_text(rate / national_rate - 1, "England and Wales") if national_rate else None

# Share with no suspect identified, among crimes that have an outcome recorded
with_outcome = outcomes[outcomes["outcome"] != "No outcome recorded"]
no_suspect = with_outcome.loc[with_outcome["outcome"] == NO_SUSPECT, "crimes"].sum()
no_suspect_share = f"{no_suspect / with_outcome['crimes'].sum():.0%}" if len(with_outcome) else "n/a"

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total crimes", f"{monthly.sum():,}")
col2.metric(f"{months[0]:%b} to {months[-1]:%b %Y}", f"{this_year:,}", change,
            delta_color="inverse")
col3.metric("Per 1,000 residents, last 12 months",
            "n/a" if pd.isna(rate) else f"{rate:.1f}", None if pd.isna(rate) else vs_national,
            delta_color="inverse",
            help="Crimes per 1,000 people living here (Census 2021). City centres score "
                 "high because many victims are visitors, not residents.")
col4.metric("No suspect identified", no_suspect_share,
            help="Share of crimes with a recorded outcome. Anti-social behaviour has no outcomes.")

trend_tab, types_tab, ranking_tab, map_tab, outcomes_tab = st.tabs(
    ["Trend", "Crime types", "Rankings", "Map", "Outcomes"])

# ---- Trend: monthly line, then a month-by-year heatmap ----
with trend_tab:
    if compare:
        st.subheader("Crimes per 1,000 residents, per month")
        lines = pd.DataFrame({names[code]: monthly_crimes(code) * 1000 / population[code]
                              for code in rated})
        st.line_chart(lines, y_label="Crimes per 1,000 residents")
    else:
        st.subheader("Crimes per month")
        st.line_chart(monthly, y_label="Crimes")

    st.subheader("Seasonal pattern")
    season = monthly.rename("crimes").rename_axis("date").reset_index()
    season["year"] = season["date"].dt.year
    season["month"] = season["date"].dt.strftime("%b")
    st.altair_chart(
        alt.Chart(season).mark_rect().encode(
            x=alt.X("month:O", sort=list(pd.date_range("2000-01", periods=12, freq="MS")
                                         .strftime("%b")), title=None,
                      axis=alt.Axis(labelAngle=0, orient="top")),
            y=alt.Y("year:O", title=None),
            color=alt.Color("crimes:Q", title="Crimes", scale=alt.Scale(scheme="oranges"),
                            # shorter than the chart, leaving room for the legend's title
                            legend=alt.Legend(
                                gradientLength=max(60, 50 * season["year"].nunique() - 70))),
            tooltip=["month", "year", alt.Tooltip("crimes:Q", format=",")],
        ).properties(height=50 * season["year"].nunique()),
        width="stretch")
    st.caption(f"Each square is one month. Data starts in {first:%B %Y}.")

# ---- Crime types: this area's mix per resident, against England and Wales ----
with types_tab:
    st.subheader("Crime types, per 1,000 residents, last 12 months")
    mix = query("""
        SELECT level, area_code, crime_type, sum(crimes)::BIGINT AS crimes
        FROM crimes_by_month
        WHERE month >= ? AND (level = 'Country' OR (level = ? AND list_contains(?, area_code)))
        GROUP BY ALL""", [year_start, level, rated])
    mix["place"] = [names[code] if lvl == level else "England and Wales"
                    for lvl, code in zip(mix["level"], mix["area_code"])]
    mix = mix.groupby(["place", "crime_type"], as_index=False)["crimes"].sum()
    residents = {names[code]: population[code] for code in rated}
    residents["England and Wales"] = country["population"].sum()
    mix["rate"] = 1000 * mix["crimes"] / mix["place"].map(residents)
    place_order = [names[code] for code in rated] + ["England and Wales"]
    order = (mix[mix["place"] == place_order[0]].sort_values("rate", ascending=False)
             ["crime_type"].tolist())
    st.altair_chart(
        alt.Chart(mix).mark_bar().encode(
            y=alt.Y("crime_type:N", sort=order, title=None, axis=alt.Axis(labelLimit=250)),
            yOffset=alt.YOffset("place:N", sort=place_order),
            x=alt.X("rate:Q", title="Crimes per 1,000 residents"),
            color=alt.Color("place:N", sort=place_order, title=None,
                            scale=alt.Scale(range=[HIGHLIGHT, "#3a86ff", OTHER]
                                            if len(place_order) == 3 else [HIGHLIGHT, OTHER]),
                            legend=alt.Legend(orient="top")),
            tooltip=["place", "crime_type", alt.Tooltip("crimes:Q", format=","),
                     alt.Tooltip("rate:Q", format=".2f")]),
        width="stretch")
    st.caption("Shows every crime type, whatever is chosen in the sidebar.")

# ---- Rankings: the areas with the highest rate, with the chosen ones highlighted ----
with ranking_tab:
    ranked = rates[rates["population"] >= MIN_POPULATION]
    ranked = ranked.sort_values(["rate", "area_code"], ascending=[False, True],
                                ignore_index=True)
    ranked["rank"] = ranked.index + 1
    kind = level.lower() if level != "Town or city" else "towns and cities"
    plural = {"district": "districts", "county": "counties", "region": "regions",
              "country": "countries"}.get(kind, kind)
    st.subheader(f"{crime_type} per 1,000 residents, last 12 months: highest {plural}")
    mine = ranked[ranked["area_code"] == area]
    if len(mine):
        st.write(f"**{names[area]}** ranks **{mine['rank'].iloc[0]:,} of {len(ranked):,}** "
                 f"{plural}, where 1 is the highest rate.")
    elif not population[area]:
        st.write(f"{names[area]} isn't ranked, because its police force publishes no data.")
    else:
        st.write(f"{names[area]} has fewer than {MIN_POPULATION:,} residents, so it isn't ranked.")
    shown = pd.concat([ranked.head(15), ranked[ranked["area_code"].isin(places)]])
    shown = shown.drop_duplicates("area_code")
    shown["label"] = shown["rank"].astype(str) + ". " + shown["area_name"]
    shown["chosen"] = shown["area_code"].isin(places)
    st.altair_chart(
        alt.Chart(shown).mark_bar().encode(
            y=alt.Y("label:N", sort=alt.EncodingSortField("rank"), title=None,
                    axis=alt.Axis(labelLimit=250)),
            x=alt.X("rate:Q", title="Crimes per 1,000 residents"),
            color=alt.condition("datum.chosen", alt.value(HIGHLIGHT), alt.value(OTHER)),
            tooltip=[alt.Tooltip("area_name", title="Area"), alt.Tooltip("crimes:Q", format=","),
                     alt.Tooltip("population:Q", format=","),
                     alt.Tooltip("rate:Q", format=".2f")]),
        width="stretch")
    st.caption(f"Places with fewer than {MIN_POPULATION:,} residents, such as the City of "
               "London, are left out: a handful of crimes, or many visitors, can swing their "
               "rate. City centres rank high because many victims are visitors, not residents.")


@st.cache_data
def shapes(level):
    rows = query("SELECT area_code, geometry FROM boundaries WHERE level = ?", [level])
    return dict(zip(rows["area_code"], rows["geometry"].map(json.loads)))


# ---- Map: every area at this level, coloured by rate ----
with map_tab:
    if level == "Town or city":
        st.info("Maps are available for districts, counties, regions and countries.")
    else:
        st.subheader(f"{crime_type} per 1,000 residents, last 12 months")
        outlines = shapes(level)
        mapped = rates[rates["area_code"].isin(outlines)].copy()
        # Split areas into (up to) seven equal-sized groups by rate, so one extreme
        # area such as the City of London can't wash out the colours of the rest
        has_rate = mapped["rate"].notna()
        groups = pd.qcut(mapped.loc[has_rate, "rate"].rank(method="first"),
                         min(7, has_rate.sum()), labels=False)
        bands = mapped[has_rate].groupby(groups)["rate"].agg(["min", "max"])
        labels = [f"{low:,.1f} to {high:,.1f}" for low, high in zip(bands["min"], bands["max"])]
        mapped["band"] = "No data"
        mapped.loc[has_rate, "band"] = [labels[group] for group in groups]
        colours = [ORANGES[round(i * 6 / max(len(labels) - 1, 1))] for i in range(len(labels))]
        features = [{"type": "Feature", "geometry": outlines[row.area_code],
                     "properties": {"name": row.area_name,
                                    "rate": None if pd.isna(row.rate) else round(row.rate, 2),
                                    "crimes": int(row.crimes), "band": row.band,
                                    "chosen": row.area_code in places}}
                    for row in mapped.itertuples()]

        def layer(chosen_only):
            data = alt.Data(values=[f for f in features
                                    if f["properties"]["chosen"] or not chosen_only])
            return alt.Chart(data).project(type="mercator")

        st.altair_chart(
            alt.layer(
                layer(False).mark_geoshape(stroke="white", strokeWidth=0.3).encode(
                    color=alt.Color("properties.band:O", title="Per 1,000",
                                    scale=alt.Scale(domain=[*labels[::-1], "No data"],
                                                    range=[*colours[::-1], NO_DATA])),
                    tooltip=[alt.Tooltip("properties.name:N", title="Area"),
                             alt.Tooltip("properties.crimes:Q", title="Crimes", format=","),
                             alt.Tooltip("properties.rate:Q", title="Per 1,000")]),
                layer(True).mark_geoshape(fill=None, stroke="#3a86ff", strokeWidth=2.5),
            ).properties(height=650),
            width="stretch")
        st.caption("Areas are split into seven equal-sized groups by rate. The chosen area "
                   "is outlined in blue. Grey areas are policed by a force that publishes "
                   "no data. Boundaries: ONS, generalised.")

# ---- Outcomes: the latest outcome of each crime, then how outcomes change by month ----
with outcomes_tab:
    st.subheader("Latest outcomes")
    st.altair_chart(
        alt.Chart(outcomes.head(8)).mark_bar(color="#83c9ff").encode(
            y=alt.Y("outcome:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)),
            x=alt.X("crimes:Q", title="Crimes"),
            tooltip=["outcome", alt.Tooltip("crimes:Q", format=",")]),
        width="stretch")

    over_time = query(f"""
        SELECT month, outcome_group, sum(crimes)::BIGINT AS crimes FROM outcomes_by_month
        WHERE level = ? AND area_code = ? {type_filter}
        GROUP BY ALL""", [level, area, *type_params])
    over_time["order"] = over_time["outcome_group"].map(list(OUTCOME_COLOURS).index)
    st.subheader("Outcomes by the month the crime happened")
    if over_time.empty:
        st.info("Anti-social behaviour has no outcomes." if crime_type == "Anti-social behaviour"
                else "No outcomes were recorded here.")
    else:
        st.altair_chart(
            alt.Chart(over_time).mark_area().encode(
                x=alt.X("month:T", title=None),
                y=alt.Y("crimes:Q", stack="normalize", title="Share of crimes",
                        axis=alt.Axis(format="%")),
                color=alt.Color("outcome_group:N", title=None,
                                legend=alt.Legend(orient="bottom", columns=3, labelLimit=250),
                                scale=alt.Scale(domain=list(OUTCOME_COLOURS),
                                                range=list(OUTCOME_COLOURS.values()))),
                order=alt.Order("order:Q"),
                tooltip=["month:T", "outcome_group", alt.Tooltip("crimes:Q", format=",")]),
            width="stretch")
        st.caption("Each crime shows its latest outcome. Recent crimes are more often still "
                   "under investigation, so the right-hand edge will change as cases close.")

st.caption("Towns and cities are ONS built-up areas. Crimes are placed in areas by their "
           "approximate location. Crimes with no location are not included.")
