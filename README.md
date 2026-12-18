# UK Police Crime Data Pipeline

An ELT pipeline that loads every street-level crime recorded in England and Wales into a DuckDB warehouse, models it in SQL, tests it and serves it through a Streamlit app. It refreshes itself every week with GitHub Actions.

[![Refresh crime data](https://github.com/aneeqkakroo/CrimeGrid/actions/workflows/refresh-data.yml/badge.svg)](https://github.com/aneeqkakroo/CrimeGrid/actions/workflows/refresh-data.yml)

<!-- App link goes here once the Streamlit app is live:
**[Open the app →](APP-LINK)**
-->

![Screenshot of the app](charts/app.png)

## What it does

- Loads **17.8 million crimes** (Nov 2023 to Oct 2026) from the [data.police.uk](https://data.police.uk) bulk archive
- Places each crime in its **town or city, district, county, region and country** using official ONS lookups
- Lets anyone explore **4,600+ areas** by crime type: monthly trend, year-on-year change and outcomes
- Rebuilds, tests and republishes the data **every Monday**, with no manual steps

## Architecture

```mermaid
flowchart LR
    A[data.police.uk<br/>monthly archive<br/>1.7 GB zip] -->|HTTP Range requests<br/>~20 MB per month| B
    O[ONS lookups<br/>ArcGIS REST API] --> B
    subgraph W [DuckDB warehouse]
        B[raw<br/>as received] --> C[staging<br/>typed + cleaned]
        C --> D[marts<br/>summaries]
    end
    D -->|Parquet, 2 MB| E[app_data/]
    E --> F[Streamlit app]
    G[GitHub Actions<br/>weekly] -.->|build, test, commit| W
```

| Layer | What it holds | Written in |
|---|---|---|
| `raw` | Crime CSVs exactly as published, every column as text, plus a load log | Python |
| `ref` | ONS lookups: small area → ward → district → county → region | Python |
| `staging` | Typed, cleaned crimes and an area hierarchy | SQL |
| `mart` | Crimes by area, month and type, and outcomes by area | SQL |

## Engineering decisions

**Bulk archive instead of the API.** The police API works one area at a time. Covering every neighbourhood for 36 months would take about 177,000 requests, or roughly 16 hours at the observed rate limit. The monthly archive contains everything, but it's a 1.7 GB zip, so the pipeline reads it **remotely with HTTP Range requests** and downloads only the ~20 MB of files it needs for each month.

**Idempotent, incremental loads.** Each month is deleted and reloaded inside one transaction, with a rollback on failure. Running the pipeline twice never duplicates data: a re-run takes about 15 seconds.

**Late-arriving data.** Forces sometimes publish late: in the October 2026 archive, Nottinghamshire and South Wales hadn't reported yet. The newest 3 months are reloaded on every run, so late data is picked up automatically.

**Raw layer as text.** Raw tables store every value as text, so a malformed value can't make a load fail. Types are set in staging with `TRY_CAST`, where problems can be measured instead of crashing the pipeline.

**Areas from official codes, not coordinates.** Every crime comes with an ONS small-area code (LSOA). Joining that to ONS lookups gives exact, consistent geography with no spatial joins.

**Small, reproducible outputs.** The 1 GB warehouse stays out of Git. The app reads 2 MB of Parquet files, which are byte-identical between runs, so the weekly job only commits when the data actually changes.

## Data quality

`pytest` runs 11 checks after every build, and the weekly job won't publish if any fail:

- no missing months, and the load log matches the loaded rows
- at least 40 of 44 forces reported in every month
- only the 14 known crime types
- every coordinate is inside the UK
- every area code matches the ONS lookup
- duplicate crimes stay under 1%
- every geography level adds up to the same national total
- the exported app files match the warehouse

**Found along the way:** crime IDs are **not unique**. Some crimes are published twice in the same month with different outcomes, and Northern Ireland reuses IDs across months. The pipeline counts rows the way police.uk does, and a test makes sure duplicates stay rare.

## Run it yourself

Requires Python 3.13 or later.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-pipeline.txt -r requirements.txt

python -m pipeline.run   # full load, about 3 minutes
python -m pytest -v      # data quality checks
streamlit run app.py     # open http://localhost:8501
```

For a quick test, `python -m pipeline.run --max-months 2` loads only the latest two months.

## Project structure

```
pipeline/       extract, load and transform steps, plus run.py to run them all
sql/            staging and mart models (DuckDB SQL)
tests/          data quality tests
app.py          Streamlit app
app_data/       Parquet tables the app reads (refreshed weekly)
.github/        weekly refresh workflow
notebooks/      the original Cambridge analysis, built on the police API
archive/        early scripts that mapped police neighbourhood boundaries
```

## Where it started: bike theft in Cambridge

The project began as a study of bike theft in Cambridge using the police API. The [notebooks](notebooks/) cover fetching crimes for each neighbourhood boundary, cleaning them and analysing them. Findings for November 2023 to October 2026:

- **3,089** bike thefts were recorded. **40%** were in the City Centre and West neighbourhood, which also had the most per km².
- Recorded bike thefts in May to October 2026 were **up 61%** on the same months in 2025 (674 compared with 419).
- **86%** ended with no suspect identified, and that was similar in every neighbourhood.

The pipeline reproduces the same Cambridge figures from the bulk data.

![Bike theft by neighbourhood](charts/map.png)

## Limitations

- **Approximate locations.** The police move each crime to a nearby point to protect privacy, so small areas are less precise.
- **Coverage.** The app covers England and Wales. Northern Ireland's crimes (about 417,000) have no ONS small-area code, and around 250,000 crimes have no location at all, so neither is included.
- **Recorded crime only.** These are crimes reported to and recorded by the police, which depends on reporting and recording practices, not just how much crime happens.
- **Rolling window.** Each archive holds 36 months, and the warehouse is rebuilt every week, so the app shows the latest 36 months rather than a growing history.
- **Counts, not rates.** Areas are compared by number of crimes, not per resident. City centres look high partly because many victims are visitors.

## Data sources

- Crime data: [data.police.uk](https://data.police.uk), under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)
- Geography lookups: [ONS Open Geography Portal](https://geoportal.statistics.gov.uk), under the Open Government Licence. Contains OS data © Crown copyright and database right.