# Data dictionary

## Raw sources (`data/raw/`)

| File | Rows | Description |
|---|---:|---|
| `shipments_raw.csv` | 54,363 | ERP purchase-order line extract, every column stored as text, with defects |
| `inventory_weekly.csv` | 83,408 | WMS weekly stock snapshot per SKU x DC (104 weeks x 802 SKU-DC pairs) |
| `products.csv` | 240 | Product master |
| `suppliers.csv` | 36 | Supplier master (inconsistent country spelling) |
| `warehouses.csv` | 8 | Distribution centres with coordinates |
| `carriers.csv` | 8 | Carrier master |
| `_ground_truth.json` | - | Planted effects and injected defect counts, used only by the tests |

### Defects injected into `shipments_raw.csv`

| Defect | Rows | ETL treatment |
|---|---:|---|
| Exact duplicates (re-sent EDI) | 799 | dropped |
| Near duplicates (different casing) | 266 | become exact after standardizing, then dropped |
| Supplier ID with whitespace / lower case | 1,068 | trim + upper |
| Transport mode synonyms (`Sea`, `TRUCK`, `Air Freight`, ...) | 5,185 | mapped |
| Dates in `DD-Mon-YYYY` instead of ISO | ~15% per column | parsed |
| Freight cost as `$1,234.50` | ~20% | parsed |
| Blank freight cost | 235 | imputed from route median cost per unit, `freight_imputed = 1` |
| Blank carrier | 510 | `Unknown` (carrier_key 0) |
| Delivery date before order date | 107 | dropped |
| Delivery year typo (+1 year) | 177 | dropped (lead time > 180 days) |
| Missing delivery although promise long past | 207 | dropped |
| Negative quantity | 57 | dropped |
| SKU not in product master | 58 | dropped |

## Dimensions

### dim_date
| Column | Type | Notes |
|---|---|---|
| date_key | int PK | yyyymmdd |
| date | date | marked as date table in Power BI |
| year, quarter, month_num, month_name, year_month | | `month_name` sorted by `month_num` |
| week_start | date | Monday of the week |
| iso_week, day_of_week, is_weekend | | |

### dim_product
| Column | Notes |
|---|---|
| product_key | surrogate PK |
| sku | natural key, e.g. `SKU-10001` |
| product_name, category | 6 categories |
| supplier_id | single-sourced: each SKU has one supplier |
| unit_cost_usd, unit_weight_kg | |
| annual_consumption_usd | units shipped x unit cost / 2 years |
| abc_class | A = top 80% of consumption value, B = next 15%, C = last 5% |

### dim_supplier
`supplier_key`, `supplier_id`, `supplier_name`, `country` (cleaned), `region`, `origin_port`,
`latitude`, `longitude`, `processing_days_mean` (quoted production time).

### dim_warehouse
`warehouse_key`, `warehouse_code` (`DC-LAX` ...), `city`, `country`, `region`, `latitude`,
`longitude`.

### dim_carrier
`carrier_key` (0 = Unknown), `carrier_id`, `carrier_name`, `mode`.

### dim_route
One row per origin port -> DC -> mode combination that has shipments (257).
`route_key`, `origin_port`, `warehouse_code`, `transport_mode`, `origin_country`,
`origin_region`, `origin_lat/lon`, `dest_city`, `dest_region`, `dest_lat/lon`, `distance_km`
(great circle), `route_name` (`Hai Phong → Los Angeles (Ocean)`), `lane` (`Asia → North America`).

## Facts

### fact_shipments (grain: purchase-order line)
| Column | Notes |
|---|---|
| shipment_id | PK |
| po_number | |
| order/promised/ship/delivery_date_key | role-playing FKs to dim_date; delivery NULL while open |
| product/supplier/warehouse/carrier/route_key | FKs |
| transport_mode | Ocean / Air / Road / Rail (degenerate dimension) |
| status | `DELIVERED` or `OPEN` |
| qty_ordered, qty_delivered | |
| freight_cost_usd, freight_imputed | |
| order_value_usd | qty_ordered x unit cost |
| lead_time_days | delivery - order |
| transit_days | delivery - ship |
| delay_days | delivery - promised (negative = early) |
| is_on_time | delay_days <= 0 (NULL if open) |
| is_in_full | qty_delivered >= qty_ordered (NULL if open) |
| is_otif | is_on_time AND is_in_full (NULL if open) |
| fill_rate | min(qty_delivered / qty_ordered, 1) |
| is_lead_time_outlier | IQR and MAD both flag the line within its route |

### fact_inventory_weekly (grain: SKU x DC x week)
| Column | Notes |
|---|---|
| snapshot_date_key, product_key, warehouse_key | composite PK |
| opening_on_hand, units_received, units_demanded, units_shipped, closing_on_hand | balance: opening + received - shipped = closing |
| inventory_value_usd | closing_on_hand x unit cost (semi-additive) |
| cogs_usd | units_shipped x unit cost (additive) |
| lost_sales_units | demanded - shipped |
| is_stockout | 1 if any demand went unfilled that week |

### fact_inventory_policy (grain: SKU x DC)
| Column | Notes |
|---|---|
| abc_class, service_level, z | A 98% (z 2.05), B 95% (1.64), C 90% (1.28) |
| d_avg, sigma_d | daily demand mean / std (from weekly: σ/√7) |
| lt_avg, lt_std, lt_obs | lead time mean / std / count, outliers excluded |
| lt_std_incl_outliers, safety_stock_incl_outliers | sensitivity: same model with outliers kept |
| safety_stock | ceil(Z x √(LT x σd² + d² x σLT²)) |
| reorder_point | ceil(d x LT + SS) |
| cycle_stock | d x review period (11 days) / 2 |
| target_avg_inventory | SS + cycle stock |
| current_avg_on_hand | mean closing stock, last 13 weeks |
| recent_stockout_weeks | stockout weeks in the last 13 |
| excess_units, excess_value_usd | current - target (negative = shortfall) |
| stock_status | Understocked (< SS), Overstocked (> 1.5 x target), else Healthy |
