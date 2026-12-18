-- Staging: clean, typed versions of the raw and reference tables.

-- One row per crime, with proper types and blanks turned into NULLs
CREATE OR REPLACE VIEW staging.crimes AS
SELECT
    NULLIF(crime_id, '')                   AS crime_id,
    strptime(month, '%Y-%m')::DATE         AS month,
    crime_type,
    COALESCE(NULLIF(last_outcome, ''), 'No outcome recorded') AS outcome,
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
    r.CTRY26CD   AS country_code, r.CTRY26NM AS country
FROM ref.lsoa_to_ward AS w
JOIN ref.ward_to_region AS r ON r.WD26CD = w.WD26CD
LEFT JOIN ref.lsoa_to_town AS t ON t.LSOA21CD = w.LSOA21CD;

-- The same, as one row per small area per level (LSOAs outside towns have no town row)
CREATE OR REPLACE TABLE staging.area_levels AS
SELECT lsoa_code, 'Town or city' AS level, town_code AS area_code, town AS area_name
    FROM staging.lsoa_areas WHERE town_code IS NOT NULL
UNION ALL SELECT lsoa_code, 'District', district_code, district FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'County', county_code, county FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'Region', COALESCE(region_code, country_code),
                 COALESCE(region, country) FROM staging.lsoa_areas
UNION ALL SELECT lsoa_code, 'Country', country_code, country FROM staging.lsoa_areas;