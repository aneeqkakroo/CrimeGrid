import pandas as pd
import streamlit as st

st.set_page_config(page_title="Bike theft in Cambridge", layout="wide")


@st.cache_data
def load_data():
    crimes = pd.read_parquet("data/crimes.parquet")
    hoods = pd.read_parquet("data/neighbourhoods.parquet",
                            columns=["neighbourhood_id", "neighbourhood_name"])
    return crimes.merge(hoods, on="neighbourhood_id", how="left")


df = load_data()

st.title("Crime in Cambridge")

# Sidebar filters
areas = ["All of Cambridge"] + sorted(df["neighbourhood_name"].unique())
area = st.sidebar.selectbox("Neighbourhood", areas)

categories = sorted(df["category"].unique())
category = st.sidebar.selectbox("Crime type", categories,
                                index=categories.index("bicycle-theft"))

# Keep only the rows that match the filters
selected = df[df["category"] == category]
if area != "All of Cambridge":
    selected = selected[selected["neighbourhood_name"] == area]

# Headline numbers
monthly = selected.groupby("month").size()
this_year = monthly["2026-05":"2026-10"].sum()
last_year = monthly[...].sum()
no_suspect = (selected["outcome"] == "Investigation complete; no suspect identified").mean()

col1, col2, col3 = st.columns(3)
col1.metric("Crimes, Nov 2023 to Oct 2026", f"{len(selected):,}")
col2.metric("May to Oct 2026", f"{this_year:,}", f"{(this_year / last_year - 1):+.0%} on 2025")
col3.metric("No suspect identified", f"{no_suspect:.0%}")

st.subheader("Crimes per month")
st.line_chart(monthly)

st.subheader("Where they happened")
st.map(selected, latitude="lat", longitude="lng", size=20)
st.caption("Locations are approximate: the police move each crime to a nearby point to protect privacy.")