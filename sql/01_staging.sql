-- Staging: clean, typed versions of the raw and reference tables.

-- One row per crime, with proper types and blanks turned into NULLs
CREATE OR REPLACE VIEW staging.crimes AS
SELECT
    NULLIF(crime_id, '')                   AS crime_id,
    strptime(month, '%Y-%m')::DATE         AS month,
    crime_type,
    COALESCE(NULLIF(last_outcome, ''), 'No outcome recorded') AS outcome,
    -- The 16 outcomes grouped into a few that are easier to chart
    CASE
        WHEN NULLIF(last_outcome, '') IS NULL THEN 'No outcome recorded'
        WHEN last_outcome = 'Under investigation' THEN 'Under investigation'
        WHEN last_outcome = 'Investigation complete; no suspect identified'
            THEN 'No suspect identified'
        WHEN last_outcome = 'Unable to prosecute suspect'
          OR last_outcome LIKE '%not in the public interest'
            THEN 'Suspect found, not prosecuted'
        WHEN last_outcome IN ('Awaiting court outcome', 'Court result unavailable',
                              'Suspect charged as part of another case')
            THEN 'Charged'
        WHEN last_outcome = 'Status update unavailable' THEN 'Status unavailable'
        ELSE 'Other action taken'   -- cautions, penalties, local resolutions, other agencies
    END                                    AS outcome_group,
    reported_by,
    TRY_CAST(longitude AS DOUBLE)          AS lng,
    TRY_CAST(latitude AS DOUBLE)           AS lat,
    NULLIF(lsoa_code, '')                  AS lsoa_code
FROM raw.street_crimes;

-- Every small area (LSOA) with the bigger areas it belongs to
CREATE OR REPLACE TABLE staging.lsoa_areas AS
SELECT
    w.LSOA21CD   AS lsoa_code,
    t.BUA22CD    AS town_code,   t.BUA22NM   AS town,
    w.LAD26CD    AS district_code, w.LAD26NM AS district,
    r.CTYUA26CD  AS county_code, r.CTYUA26NM AS county,
    r.RGN26CD    AS region_code, r.RGN26NM   AS region,
    r.CTRY26CD   AS country_code, r.CTRY26NM AS country,
    f.PFA26CD    AS force_code,  f.PFA26NM   AS force
FROM ref.lsoa_to_ward AS w
JOIN ref.ward_to_region AS r ON r.WD26CD = w.WD26CD
LEFT JOIN ref.lsoa_to_town AS t ON t.LSOA21CD = w.LSOA21CD
-- Each district is policed by one force (the lookup has a row per safety partnership)
LEFT JOIN (SELECT DISTINCT LAD26CD, PFA26CD, PFA26NM FROM ref.district_to_force) AS f
       ON f.LAD26CD = w.LAD26CD;

-- The same, as one row per small area per level (LSOAs outside towns have no town row)
CREATE OR REPLACE TABLE staging.area_levels AS
SELECT lsoa_code, 'Town or city' AS level, town_code AS area_code, town AS area_name
    FROM staging.lsoa_areas WHERE town_code IS NOT NULL
UNION ALL SELECT lsoa_code, 'District', district_code, district FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'County', county_code, county FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'Region', COALESCE(region_code, country_code),
                 COALESCE(region, country) FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'Country', country_code, country FROM staging.lsoa_areas;

-- Police forces, and whether each one publishes data. A force that publishes
-- nothing still shows a few crimes in its area, recorded by neighbouring forces
-- or British Transport Police, so "no data" means a rate far below every other force.
CREATE OR REPLACE TABLE staging.forces AS
WITH residents AS (
    SELECT l.force_code, l.force, sum(p.population) AS population
    FROM staging.lsoa_areas AS l JOIN ref.population AS p USING (lsoa_code)
    GROUP BY ALL),
recorded AS (
    SELECT l.force_code, count(*) AS crimes
    FROM staging.crimes AS c JOIN staging.lsoa_areas AS l USING (lsoa_code)
    GROUP BY ALL),
national AS (
    SELECT 1000.0 * count(*) / (SELECT sum(population) FROM ref.population) AS rate
    FROM staging.crimes WHERE lsoa_code IS NOT NULL)
SELECT r.force_code, r.force, r.population::BIGINT AS population,
       coalesce(c.crimes, 0) AS crimes,
       1000.0 * coalesce(c.crimes, 0) / r.population AS crimes_per_1000,
       crimes_per_1000 >= 0.1 * (SELECT rate FROM national) AS has_data
FROM residents AS r
LEFT JOIN recorded AS c USING (force_code);

-- Census 2021 residents per area at every level, and how many of them live
-- where the police publish data (rates are worked out from those residents only)
CREATE OR REPLACE TABLE staging.area_population AS
SELECT a.level, a.area_code,
       sum(p.population)::BIGINT AS population,
       coalesce(sum(p.population) FILTER (WHERE f.has_data), 0)::BIGINT AS population_with_data,
       string_agg(DISTINCT f.force, ', ' ORDER BY f.force)
           FILTER (WHERE NOT f.has_data) AS forces_without_data
FROM staging.area_levels AS a
JOIN ref.population AS p USING (lsoa_code)
JOIN staging.lsoa_areas AS l USING (lsoa_code)
JOIN staging.forces AS f USING (force_code)
GROUP BY ALL;
