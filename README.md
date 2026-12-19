# CrimeGrid: police-recorded crime in England and Wales

An ELT pipeline that loads every street-level crime published for England and Wales into a DuckDB warehouse, joins it to official geography and census data, models it in SQL, tests it and serves it through a Streamlit app. A GitHub Action rebuilds and republishes everything every week.

[![Refresh crime data](https://github.com/aneeqkakroo/CrimeGrid/actions/workflows/refresh-data.yml/badge.svg)](https://github.com/aneeqkakroo/CrimeGrid/actions/workflows/refresh-data.yml)

**[Open the app →](https://crimegrid-uk.streamlit.app/)**

![The app showing bicycle theft in Cambridge: 3,089 crimes, up 61% on a year earlier, 7.2 per 1,000 residents](charts/app.png)

## What it does

- Loads **17.8 million crimes** (November 2023 to October 2026) from the [data.police.uk](https://data.police.uk) bulk archive
- Places every crime in its **town or city, district, county, region and country**, 4,663 areas in all, using official ONS lookups
- Adds **Census 2021 population** and **ONS boundaries**, so areas can be compared per resident and mapped
- **Detects police forces that publish no data** and leaves them out of rates, rankings and the map
- Rebuilds, tests and republishes the data **every Monday**, with no manual steps

## The app

Pick any area, a crime type and, optionally, a second area to compare with. Headline figures show total crimes, the latest six months against a year earlier, crimes per 1,000 residents against England and Wales, and the share of crimes where no suspect was identified. Five tabs go deeper.

**Trend:** crimes per month, and a heatmap that shows the seasons. Bike theft in Cambridge climbs through the summer and peaked in October 2026.

![Seasonal heatmap of bicycle theft in Cambridge, by month and year](charts/app-seasonal.png)

**Crime types:** the area's mix per resident, next to the comparison area and England and Wales.

![Crime types per 1,000 residents in Cambridge, Oxford, and England and Wales](charts/app-crime-types.png)

**Rankings:** the areas with the highest rate, with the chosen areas highlighted. Cambridge and Oxford have the highest bike theft rates of all 306 ranked districts.

![Districts ranked by bicycle theft per 1,000 residents, with Cambridge first and Oxford second](charts/app-rankings.png)

**Map:** every district, county or region, coloured in seven equal-sized groups so one extreme area can't wash out the rest. Greater Manchester is grey because its police force publishes no data.

![Map of districts in England and Wales coloured by bicycle theft per 1,000 residents](charts/app-map.png)

**Outcomes:** the latest outcome of each crime, and how outcomes vary by the month the crime happened. For bike theft in Cambridge, almost every case ends with no suspect identified.

![Latest outcomes of bicycle theft in Cambridge, and outcomes by month](charts/app-outcomes.png)

## Architecture

```mermaid
flowchart LR
    A[data.police.uk<br/>monthly archive<br/>1.7 GB zip] -->|HTTP Range requests<br/>~20 MB per month| B
    O[ONS lookups + boundaries<br/>ArcGIS REST API] --> R
    N[Census 2021 population<br/>Nomis API] --> R
    subgraph W [DuckDB warehouse]
        B[raw<br/>crimes as received] --> C[staging<br/>typed + cleaned]
        R[ref<br/>reference tables] --> C
        C --> D[mart<br/>summaries]
    end
    D -->|Parquet, 6 MB| E[app_data/]
    E --> F[Streamlit app]
    G[GitHub Actions<br/>every Monday] -.->|build, test, commit| W
```

| Layer | What it holds | Written in |
|---|---|---|
| `raw` | Crime CSVs exactly as published, every column as text, plus a load log | Python |
| `ref` | ONS lookups (small area → ward → district → county → region, and district → police force), Census 2021 population, map boundaries | Python |
| `staging` | Typed, cleaned crimes; the area hierarchy; population per area; which police forces publish data | SQL |
| `mart` | Crimes by area, month and type; outcomes, and grouped outcomes by month; areas with their population; map outlines | SQL |

## Engineering decisions

**Bulk archive instead of the API.** The police API works one area at a time. Covering every neighbourhood for 36 months would take about 177,000 requests, or roughly 16 hours at the observed rate limit. The monthly archive contains everything, but it's a 1.7 GB zip, so the pipeline reads it **remotely with HTTP Range requests** and downloads only the ~20 MB it needs for each month.

**Idempotent, incremental loads.** Each month is deleted and reloaded inside one transaction, with a rollback on failure. Running the pipeline twice never duplicates data, and a re-run takes under 30 seconds.

**Late-arriving data.** Forces sometimes publish late: in the October 2026 archive, Nottinghamshire and South Wales hadn't reported yet. The newest 3 months are reloaded on every run, so late data is picked up automatically.

**Raw layer as text.** Raw tables store every value as text, so a malformed value can't make a load fail. Types are set in staging with `TRY_CAST`, where problems can be measured instead of crashing the pipeline.

**Areas from official codes, not coordinates.** Every crime comes with an ONS small-area code (LSOA). Joining that to ONS lookups gives exact, consistent geography without any spatial joins. Population comes from the census at the same small-area level, so it adds up exactly to every larger area.

**Finding a police force with no data.** Greater Manchester Police publishes nothing to data.police.uk, so its 2.9 million residents looked almost crime-free: its area showed only the odd crime recorded by neighbouring forces or British Transport Police. Rather than hard-coding the force, the pipeline works out every force's crimes per resident and flags any force below 10% of the national rate. Greater Manchester records 0.8 crimes per 1,000 residents over three years, against at least 190 for every other force. Rates use only residents whose force publishes data, areas that are partly affected (such as the North West) show a warning, and the flag clears by itself if the force starts publishing.

**Rates that can be trusted.** Places with fewer than 10,000 residents are left out of rankings, because a handful of crimes, or many visitors, can swing their rate. The City of London, with about 8,600 residents and a daytime population many times larger, would otherwise top every list.

**Small, reproducible outputs.** The 1 GB warehouse stays out of Git. The app reads 6 MB of Parquet files, which are byte-identical between runs, so the weekly job only commits when the data actually changes. The app reloads its tables whenever those files change, so a refresh never serves last week's numbers.

**Safe under concurrent use.** Streamlit serves every visitor in its own thread. The app shares one in-memory DuckDB database but gives each query its own cursor, because a DuckDB connection runs one query at a time. This bug only appeared in production, and was reproduced with a multi-threaded test before being fixed.

## Data quality

`pytest` runs 18 checks after every build, and the weekly job won't publish if any fail:

- no missing months, and the load log matches the loaded rows
- at least 40 of 44 forces reported in every month
- only the 14 known crime types
- every coordinate is inside the UK
- every area code matches the ONS lookup
- duplicate crimes stay under 1%
- every geography level adds up to the same national total
- every small area has a population, and the total matches the 2021 census (59.6 million)
- every district, county, region and country has a map outline
- grouped outcomes add up to the detailed ones
- no more than one police force is missing its data
- the exported app files match the warehouse

## What the data shows

- **A whole police force is missing.** Greater Manchester Police has no rows in any of the 36 months. Any analysis of this data that doesn't account for it will show Manchester as one of the safest places in the country.
- **Crime IDs are not unique.** Some crimes are published twice in the same month with different outcomes, and Northern Ireland reuses IDs across months. The pipeline counts rows the way police.uk does, and a test makes sure duplicates stay rare.
- **Cambridge has the highest bike theft rate in England and Wales:** 7.2 per 1,000 residents in the last 12 months, ahead of Oxford, with Westminster third. Recorded bike thefts in May to October 2026 were up 61% on a year earlier, and almost 9 in 10 cases end with no suspect identified.
- **City centres lead most rankings.** Rates are per resident, and city centres have far more visitors and workers than residents.

## Run it yourself

Requires Python 3.13 or later.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-pipeline.txt -r requirements.txt

python -m pipeline.run   # full load from scratch, about 3 minutes
python -m pytest -v      # data quality checks
streamlit run app.py     # open http://localhost:8501
```

For a quick test, `python -m pipeline.run --max-months 2` loads only the latest two months. `--refresh-lookups` downloads the reference tables again.

## Project structure

```
pipeline/       extract, load and transform steps, plus run.py to run them all
sql/            staging and mart models (DuckDB SQL)
tests/          data quality tests
app.py          Streamlit app
app_data/       Parquet tables the app reads (refreshed weekly)
.github/        weekly refresh workflow
.devcontainer/  setup for opening the project in GitHub Codespaces
notebooks/      the original Cambridge analysis, built on the police API
archive/        early scripts that mapped police neighbourhood boundaries
charts/         screenshots and charts used in this README
```

## Where it started: bike theft in Cambridge

The project began as a study of bike theft in Cambridge using the police API, which taught the basics of working with an API: requests, query parameters, rate limits and retries. The [notebooks](notebooks/) fetch crimes for each police neighbourhood boundary, clean them and analyse them:

- **3,089** bike thefts were recorded between November 2023 and October 2026. **40%** were in the City Centre and West neighbourhood, which also had the most per km².
- Almost 9 in 10 ended with no suspect identified, and that was similar in every neighbourhood.

Scaling that from 4 neighbourhoods to all of England and Wales is what led to the bulk archive, the warehouse and the pipeline. The pipeline reproduces the same Cambridge figures from the bulk data.

![Bike theft by Cambridge neighbourhood](charts/map.png)

## Limitations

- **Greater Manchester.** Its police force publishes no data, so its 10 districts have no rates and appear grey on the map.
- **Approximate locations.** The police move each crime to a nearby point to protect privacy, so small areas are less precise.
- **Coverage.** The app covers England and Wales. Northern Ireland's crimes (about 417,000) have no ONS small-area code, and around 250,000 crimes have no location at all, so neither is included.
- **Recorded crime only.** These are crimes reported to and recorded by the police. They depend on reporting and recording practices, not just on how much crime happens.
- **Rates per resident.** Rates use the 2021 census population, so they favour areas with few residents and many visitors, and don't reflect population change since 2021.
- **Rolling window.** Each archive holds 36 months, and the warehouse is rebuilt every week, so the app shows the latest 36 months rather than a growing history.

## Data sources

- Crime data: [data.police.uk](https://data.police.uk), under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)
- Geography lookups and boundaries: [ONS Open Geography Portal](https://geoportal.statistics.gov.uk), under the Open Government Licence. Contains OS data © Crown copyright and database right.
- Population: Census 2021 (TS001, usual residents) from [Nomis](https://www.nomisweb.co.uk), under the Open Government Licence
