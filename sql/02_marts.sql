-- Marts: small summary tables, ready for the app.

-- Crimes per area, month and crime type
CREATE OR REPLACE TABLE mart.crimes_by_month AS
SELECT a.level, a.area_code, a.area_name, c.month, c.crime_type, count(*) AS crimes
FROM staging.crimes AS c
JOIN staging.area_levels AS a USING (lsoa_code)
GROUP BY ALL
ORDER BY ALL;

-- Latest outcome of each crime, per area and crime type
CREATE OR REPLACE TABLE mart.outcomes AS
SELECT a.level, a.area_code, a.area_name, c.crime_type, c.outcome, count(*) AS crimes
FROM staging.crimes AS c
JOIN staging.area_levels AS a USING (lsoa_code)
GROUP BY ALL
ORDER BY ALL;

-- Grouped outcomes by the month the crime happened (anti-social behaviour has none)
CREATE OR REPLACE TABLE mart.outcomes_by_month AS
SELECT a.level, a.area_code, c.month, c.crime_type, c.outcome_group, count(*) AS crimes
FROM staging.crimes AS c
JOIN staging.area_levels AS a USING (lsoa_code)
WHERE c.outcome_group <> 'No outcome recorded'
GROUP BY ALL
ORDER BY ALL;

-- The list of areas for the app's dropdowns, biggest first, with their population
-- and any part of it whose police force publishes no data
CREATE OR REPLACE TABLE mart.areas AS
SELECT c.level, c.area_code, c.area_name, sum(c.crimes) AS total_crimes,
       p.population, p.population_with_data, p.forces_without_data
FROM mart.crimes_by_month AS c
LEFT JOIN staging.area_population AS p USING (level, area_code)
GROUP BY ALL
ORDER BY c.level, total_crimes DESC, c.area_code;

-- Map outlines for every area except towns. Wales is a country, so at region
-- level its outline comes from the country layer.
CREATE OR REPLACE TABLE mart.boundaries AS
SELECT a.level, a.area_code, b.geometry
FROM mart.areas AS a
JOIN ref.boundaries AS b
  ON b.area_code = a.area_code
 AND (b.layer = a.level OR (a.level = 'Region' AND b.layer = 'Country'))
ORDER BY a.level, a.area_code;
