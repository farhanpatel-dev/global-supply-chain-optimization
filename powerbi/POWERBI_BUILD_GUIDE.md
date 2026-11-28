# Power BI build guide

This guide takes you from the CSV star schema to the finished four-page report. It takes about 60-90
minutes the first time. A `.pbix` is a binary file and doesn't diff in Git, so the repo keeps the
pieces that matter: the data, the measures (`measures.dax`), the theme (`theme.json`) and this guide.
Save your finished file as `powerbi/Global_Supply_Chain.pbix`.

## 0. Produce the data

```bash
python -m supply_chain.pipeline
```

This writes nine CSVs to `data/processed/`:

| Table | Rows | Grain |
|---|---:|---|
| fact_shipments | ~52.7k | one purchase-order line |
| fact_inventory_weekly | ~83.4k | SKU x DC x week |
| fact_inventory_policy | 802 | SKU x DC |
| dim_date | ~1,100 | day |
| dim_product | 240 | SKU |
| dim_supplier | 36 | supplier |
| dim_warehouse | 8 | distribution centre |
| dim_carrier | 9 | carrier (key 0 = Unknown) |
| dim_route | 257 | origin port -> DC by mode |

## 1. Import (Power Query)

1. **Get Data -> Text/CSV**, or better, **Get Data -> Folder** pointed at `data/processed/` so a
   rerun of the pipeline refreshes everything in one go.
2. In Power Query, set the types:
   * `dim_date[date]`, `dim_date[week_start]` -> **Date**
   * every `*_key` column -> **Whole Number**
   * `is_*`, `qty_*`, `*_days` -> Whole Number; `*_usd`, `fill_rate`, `d_avg`, `sigma_d`, `lt_*`
     -> Decimal Number
   * `latitude`, `longitude`, `origin_lat/lon`, `dest_lat/lon` -> Decimal Number, then in the model
     set **Data category** to Latitude / Longitude
3. Close & Apply.

## 2. Model view: relationships

All relationships are **many-to-one, single direction** (dimension filters fact).

| From (many) | To (one) | Active |
|---|---|---|
| fact_shipments[promised_date_key] | dim_date[date_key] | **Yes** |
| fact_shipments[order_date_key] | dim_date[date_key] | No (dotted) |
| fact_shipments[delivery_date_key] | dim_date[date_key] | No (dotted) |
| fact_shipments[product_key] | dim_product[product_key] | Yes |
| fact_shipments[supplier_key] | dim_supplier[supplier_key] | Yes |
| fact_shipments[warehouse_key] | dim_warehouse[warehouse_key] | Yes |
| fact_shipments[carrier_key] | dim_carrier[carrier_key] | Yes |
| fact_shipments[route_key] | dim_route[route_key] | Yes |
| fact_inventory_weekly[snapshot_date_key] | dim_date[date_key] | Yes |
| fact_inventory_weekly[product_key] | dim_product[product_key] | Yes |
| fact_inventory_weekly[warehouse_key] | dim_warehouse[warehouse_key] | Yes |
| fact_inventory_policy[product_key] | dim_product[product_key] | Yes |
| fact_inventory_policy[warehouse_key] | dim_warehouse[warehouse_key] | Yes |

Then:

* Select `dim_date` -> **Table tools -> Mark as date table** -> column `date`.
* Sort `dim_date[month_name]` by `month_num` (Column tools -> Sort by column).
* Hide every `*_key` column in the fact tables (right-click -> Hide in report view) so report
  builders only drag fields from dimensions.
* Set `dim_product[abc_class]`, `dim_supplier[country]` etc. to *Don't summarize*.

Why the promised date is the active one: OTIF is judged against the date a line was due. Order-date
and delivery-date views are still there through `USERELATIONSHIP` (see `Lines Ordered (by Order
Date)` and `OTIF % (by Delivery Date)`).

## 3. Measures

1. **Home -> Enter data**, name the table `_Measures`, load it, and delete its only column once you
   have added the first measure. It then shows at the top of the field list.
2. Paste each measure from `measures.dax`. Set the formats:
   * `%` measures -> Percentage, 1 decimal
   * `... Value`, `COGS`, `Freight Cost` -> Currency, 0 decimals (display units: Millions on cards)
   * `Inventory Turnover` -> Decimal, 1 decimal, suffix "x" (custom format `0.0"x"`)
3. Put them in display folders 1-5, as the comment headers say.
4. **What-if parameter:** Modeling -> New parameter -> Numeric range. Name it `Service Level`, min
   0.80, max 0.995, increment 0.005, default 0.95, "Add slicer to this page" ticked. It feeds
   `Safety Stock Value @ Selected SL`.

## 4. Theme

View -> Themes -> Browse for themes -> `powerbi/theme.json`.

## 5. Report pages

Canvas 16:9. Keep one slicer row across the top of every page: **Year**, **Quarter**
(`dim_date`), **Region** (`dim_warehouse[region]`), **Mode** (`fact_shipments[transport_mode]`).
Sync them across pages (View -> Sync slicers).

### Page 1 - Executive overview

| Visual | Fields |
|---|---|
| 5 KPI cards | `OTIF %` (target `OTIF Target`), `On-Time %`, `In-Full %`, `Avg Lead Time (days)`, `Inventory Turnover` |
| Line chart | X `dim_date[year_month]`; Y `OTIF %`, `On-Time %`; constant line at 0.95 (Analytics pane) |
| Stacked bar | `Late Only Lines`, `Short Only Lines`, `Late and Short Lines`: why lines fail |
| Clustered bar | Y `dim_route[lane]`; X `OTIF %`; colour from `OTIF Colour` (fx -> Field value) |
| Text box | Two-line headline written from the findings (see `docs/FINDINGS.md`) |

### Page 2 - Supplier & carrier bottlenecks

| Visual | Fields |
|---|---|
| Table | `dim_supplier[supplier_id]`, `supplier_name`, `country`, `Delivered Lines`, `OTIF %`, `On-Time %`, `In-Full %`, `Avg Delay When Late (days)`, `Share of OTIF Failures (Supplier)`; data bars on Share; background colour on OTIF % via `OTIF Colour` |
| Scatter | X `Delivered Lines`, Y `OTIF %`, Details `supplier_id`, Size `OTIF Failures`. Big dots low on the chart are the bottlenecks |
| Bar | `dim_carrier[carrier_name]` vs `In-Full %` (Meridian Ocean Freight stands out) |
| Matrix | Rows `dim_warehouse[city]`, Columns `dim_date[year_month]`, Values `On-Time %`, background colour scale: the Los Angeles congestion band shows up as a heatmap |

**Drill-through page "Supplier detail":** add `dim_supplier[supplier_id]` to the drill-through
well; show the supplier's monthly OTIF line, lead-time histogram (`lead_time_days` binned by 2
days) and its routes table. Right-click any supplier -> Drill through.

### Page 3 - Global shipping routes

Power BI's built-in map plots points, not lines, so pick one of these:

* **Preferred: the "Flow Map" custom visual** (AppSource, by Microsoft Research). Origin =
  `dim_route[origin_port]`, Destination = `dim_route[dest_city]`, Origin/Destination latitude and
  longitude = the `origin_lat/lon`, `dest_lat/lon` columns, Width = `Delivered Lines`, Colour =
  `On-Time %`.
* **Without custom visuals (org policy):** an Azure Maps visual with a bubble layer, Latitude
  `dim_supplier[latitude]`, Longitude `dim_supplier[longitude]`, Size `Delivered Lines`, Colour
  `On-Time %`; a second Azure Maps visual for DCs sized by `Units Ordered`.

Next to the map: a table of `dim_route[route_name]`, `distance_km`, `Delivered Lines`,
`On-Time %`, `Avg Lead Time (days)`, `Lead Time P90 (days)`, sorted by On-Time % ascending, plus a
small-multiple line chart of `On-Time %` by month split by `transport_mode`.

### Page 4 - Inventory & safety stock

| Visual | Fields |
|---|---|
| Cards | `Inventory Turnover`, `Days of Inventory`, `Stockout Rate`, `Excess Inventory Value`, `Understocked Pairs` |
| Bar | `dim_product[category]` vs `Inventory Turnover` |
| Stacked bar | Y `dim_product[abc_class]`, X count of `fact_inventory_policy` rows, Legend `stock_status` |
| Slicer + card | `Service Level` what-if slicer; card `Safety Stock Value @ Selected SL`. Move the slider from 90% to 99% to show the cost of service |
| Table | SKU, DC, `abc_class`, `d_avg`, `lt_avg`, `lt_std`, `safety_stock`, `reorder_point`, `current_avg_on_hand`, `excess_value_usd`, `stock_status` (top N by excess value) |

### Optional page 5 - Data quality

Import `reports/data_quality_report.md` as a table (or the CSV equivalent) and show rows affected per
rule. It answers "how do I know the numbers are right?" on the spot.

## 6. Check the numbers

The report should match the Python and SQL outputs (`reports/kpi_summary.json`):

| KPI | Expected (seed 42, no filters) |
|---|---|
| Delivered Lines | 50,279 |
| OTIF % | 70.1% |
| On-Time % | 73.8% |
| In-Full % | 95.0% |
| Inventory Turnover | 13.6x |
| Stockout Rate | 1.5% |

If OTIF comes out different, the usual cause is the active date relationship (it must be promised
date) or `is_otif` imported as text.

## 7. Publish (optional)

File -> Publish -> My workspace. In the Power BI service, set a scheduled refresh (needs a gateway
for a local folder source) or switch the source to SharePoint/OneDrive.
