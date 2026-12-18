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

-- The list of areas for the app's dropdowns, biggest first
CREATE OR REPLACE TABLE mart.areas AS
SELECT level, area_code, area_name, sum(crimes) AS total_crimes
FROM mart.crimes_by_month
GROUP BY ALL
ORDER BY level, total_crimes DESC, area_code;