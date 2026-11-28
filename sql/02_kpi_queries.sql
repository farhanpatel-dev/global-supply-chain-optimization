-- KPI queries over the star schema. Each block starts with "-- name: <id>" so
-- the test suite can run it and compare against the pandas and DAX definitions.

-- name: otif_overall
-- OTIF, on-time and in-full rates over delivered lines.
SELECT
    COUNT(*)                                   AS delivered_lines,
    ROUND(AVG(is_otif)    * 1.0, 6)            AS otif_rate,
    ROUND(AVG(is_on_time) * 1.0, 6)            AS on_time_rate,
    ROUND(AVG(is_in_full) * 1.0, 6)            AS in_full_rate,
    ROUND(AVG(lead_time_days) * 1.0, 4)        AS avg_lead_time_days
FROM fact_shipments
WHERE status = 'DELIVERED';

-- name: otif_by_month
-- Bucketed by the PROMISED date (when the line was due).
SELECT
    d.year_month,
    COUNT(*)                       AS lines,
    ROUND(AVG(f.is_otif) * 1.0, 4) AS otif_rate
FROM fact_shipments f
JOIN dim_date d ON d.date_key = f.promised_date_key
WHERE f.status = 'DELIVERED'
GROUP BY d.year_month
ORDER BY d.year_month;

-- name: supplier_scorecard
-- Bottleneck ranking: which suppliers cause the most OTIF failures?
WITH base AS (
    SELECT s.supplier_id, s.supplier_name, s.country, f.is_otif, f.is_on_time, f.is_in_full,
           f.lead_time_days, f.delay_days
    FROM fact_shipments f
    JOIN dim_supplier s ON s.supplier_key = f.supplier_key
    WHERE f.status = 'DELIVERED'
),
total AS (SELECT SUM(1 - is_otif) AS failures FROM base)
SELECT
    supplier_id, supplier_name, country,
    COUNT(*)                                                    AS lines,
    ROUND(AVG(is_otif) * 1.0, 4)                                AS otif_rate,
    ROUND(AVG(is_on_time) * 1.0, 4)                             AS on_time_rate,
    ROUND(AVG(is_in_full) * 1.0, 4)                             AS in_full_rate,
    ROUND(AVG(lead_time_days) * 1.0, 1)                         AS avg_lead_time,
    SUM(1 - is_otif)                                            AS otif_failures,
    ROUND(SUM(1 - is_otif) * 1.0 / (SELECT failures FROM total), 4) AS share_of_failures
FROM base
GROUP BY supplier_id, supplier_name, country
ORDER BY otif_rate ASC;

-- name: carrier_in_full
SELECT c.carrier_name, c.mode,
       COUNT(*) AS lines,
       ROUND(AVG(f.is_in_full) * 1.0, 4) AS in_full_rate,
       ROUND(AVG(f.fill_rate)  * 1.0, 4) AS avg_fill_rate
FROM fact_shipments f
JOIN dim_carrier c ON c.carrier_key = f.carrier_key
WHERE f.status = 'DELIVERED'
GROUP BY c.carrier_name, c.mode
ORDER BY in_full_rate;

-- name: route_bottlenecks
-- Routes with at least 200 deliveries, worst on-time first.
SELECT r.route_name, r.lane, r.distance_km,
       COUNT(*)                               AS lines,
       ROUND(AVG(f.is_on_time) * 1.0, 4)      AS on_time_rate,
       ROUND(AVG(f.lead_time_days) * 1.0, 1)  AS avg_lead_time,
       ROUND(AVG(CASE WHEN f.is_on_time = 0 THEN f.delay_days END) * 1.0, 1) AS avg_delay_when_late
FROM fact_shipments f
JOIN dim_route r ON r.route_key = f.route_key
WHERE f.status = 'DELIVERED'
GROUP BY r.route_name, r.lane, r.distance_km
HAVING COUNT(*) >= 200
ORDER BY on_time_rate
LIMIT 15;

-- name: lead_time_by_mode
-- Mean and sample standard deviation of lead time, excluding flagged outliers.
SELECT transport_mode,
       COUNT(*) AS lines,
       ROUND(AVG(lead_time_days) * 1.0, 2) AS avg_lead_time,
       ROUND(SQRT(SUM((lead_time_days - m) * (lead_time_days - m)) / (COUNT(*) - 1)), 2) AS std_lead_time
FROM (
    SELECT f.*, AVG(lead_time_days) OVER (PARTITION BY transport_mode) AS m
    FROM fact_shipments f
    WHERE status = 'DELIVERED' AND is_lead_time_outlier = 0
)
GROUP BY transport_mode
ORDER BY avg_lead_time;

-- name: inventory_turnover
-- Annualised turnover = COGS x (52 / weeks) / average weekly inventory value.
WITH weekly AS (
    SELECT snapshot_date_key, SUM(inventory_value_usd) AS inv_value, SUM(cogs_usd) AS cogs
    FROM fact_inventory_weekly
    GROUP BY snapshot_date_key
)
SELECT
    ROUND(SUM(cogs), 2)                                             AS cogs_usd,
    ROUND(AVG(inv_value), 2)                                        AS avg_inventory_value_usd,
    ROUND(SUM(cogs) * 52.0 / COUNT(*) / AVG(inv_value), 4)           AS inventory_turnover,
    ROUND(365.0 / (SUM(cogs) * 52.0 / COUNT(*) / AVG(inv_value)), 1) AS days_of_inventory
FROM weekly;

-- name: turnover_by_category
WITH weekly AS (
    SELECT p.category, i.snapshot_date_key,
           SUM(i.inventory_value_usd) AS inv_value, SUM(i.cogs_usd) AS cogs,
           SUM(i.is_stockout) AS stockouts, COUNT(*) AS rows_
    FROM fact_inventory_weekly i
    JOIN dim_product p ON p.product_key = i.product_key
    GROUP BY p.category, i.snapshot_date_key
)
SELECT category,
       ROUND(SUM(cogs) * 52.0 / COUNT(*) / AVG(inv_value), 4) AS inventory_turnover,
       ROUND(SUM(stockouts) * 1.0 / SUM(rows_), 4)           AS stockout_rate
FROM weekly
GROUP BY category
ORDER BY inventory_turnover;

-- name: safety_stock_summary
-- Inventory policy health by ABC class.
SELECT abc_class,
       COUNT(*)                                                     AS sku_dc_pairs,
       SUM(CASE WHEN stock_status = 'Understocked' THEN 1 ELSE 0 END) AS understocked,
       SUM(CASE WHEN stock_status = 'Overstocked'  THEN 1 ELSE 0 END) AS overstocked,
       ROUND(SUM(CASE WHEN excess_value_usd > 0 THEN excess_value_usd ELSE 0 END), 0) AS excess_value_usd,
       ROUND(SUM(safety_stock * unit_cost_usd), 0)                  AS safety_stock_value_usd
FROM fact_inventory_policy
GROUP BY abc_class
ORDER BY abc_class;

-- name: ocean_congestion_lax
-- Monthly on-time rate for ocean freight into Los Angeles vs every other DC.
SELECT d.year_month,
       ROUND(AVG(CASE WHEN w.warehouse_code = 'DC-LAX'  THEN f.is_on_time END) * 1.0, 3) AS lax_on_time,
       ROUND(AVG(CASE WHEN w.warehouse_code <> 'DC-LAX' THEN f.is_on_time END) * 1.0, 3) AS other_on_time
FROM fact_shipments f
JOIN dim_date d      ON d.date_key = f.promised_date_key
JOIN dim_warehouse w ON w.warehouse_key = f.warehouse_key
WHERE f.status = 'DELIVERED' AND f.transport_mode = 'Ocean'
GROUP BY d.year_month
ORDER BY d.year_month;
