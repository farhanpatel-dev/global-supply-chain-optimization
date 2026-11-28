# Architecture

## Data flow

```
generate_data.py                etl.py                         schema.py / inventory.py        consumers
────────────────                ──────                         ────────────────────────        ─────────
shipments_raw.csv  (54,363) ─┐  1 standardize text            dim_date        (1,096)          Power BI  (CSV import)
inventory_weekly.csv (83,408)│  2 parse dates / money / qty   dim_product     (240)            SQLite    (sql/02_kpi_queries.sql)
suppliers.csv               ├─> 3 de-duplicate            ──> dim_supplier    (36)        ──>  Streamlit (dashboard/app.py)
products.csv                 │  4 validate (drop errors)      dim_warehouse   (8)              reports/  (json, csv, md)
warehouses.csv               │  5 derive lead time + OTIF     dim_carrier     (9)              docs/figures (png)
carriers.csv                ─┘  6 flag outliers (IQR+MAD)     dim_route       (257)
                                7 impute freight              fact_shipments          (52,693)
                                + inventory balance check     fact_inventory_weekly   (83,408)
                                                              fact_inventory_policy   (802)
```

`pipeline.py` runs all of it in about 10 seconds and is idempotent: the same seed gives the same
output, and every run rebuilds every table from raw.

## Design decisions

**Pandas for the ETL, SQL for the serving layer, DAX for the semantic layer.** Each tool does what
it is best at. Pandas handles messy parsing (mixed date formats, regex money cleaning) and
statistics (grouped quantiles, MAD). The SQL warehouse enforces keys and constraints and serves
ad-hoc queries. DAX gives business users slice-and-dice measures that respond to any filter.

**Star schema, not one flat table.**
* Power BI's VertiPaq engine compresses narrow integer-keyed fact tables well, and filters
  propagate cleanly from dimensions to facts.
* Dimensions are shared: `dim_product` and `dim_warehouse` filter both the shipment fact and the
  inventory facts, so one slicer drives OTIF and turnover together.
* Facts with different grains (PO line vs SKU-DC-week vs SKU-DC) stay separate. Flattening them
  would duplicate inventory rows per shipment and inflate sums.

**Surrogate integer keys.** Natural keys (`SUP-010`, `SKU-10001`) stay as attributes. Integer keys
are smaller, faster to join, and protect the model if a source system renumbers its IDs.
`dim_carrier` has key 0 = "Unknown" so lines with a blank carrier still join (no orphaned facts,
no blank row in visuals).

**Role-playing date dimension.** `fact_shipments` has four dates. One relationship is active
(promised date, because OTIF is judged against the due date); order and delivery dates are
inactive relationships switched on per measure with `USERELATIONSHIP`. That avoids keeping three
copies of the date table.

**Periodic snapshot for inventory.** Stock on hand is semi-additive: you can sum it across SKUs
and DCs, but not across time. Turnover therefore uses `AVERAGEX` over weeks of summed inventory
value, not `SUM`.

**Policy table as a fact.** The safety stock model writes one row per SKU-DC with its inputs (d,
σd, LT, σLT, Z) as well as its outputs. The what-if service-level slider in Power BI recomputes
safety stock from those inputs live.

**Remove data errors, flag statistical outliers.** Impossible records (delivery before order,
lead time > 180 days, orphan SKU) are dropped and counted. Unusual but possible records (a 60-day
ocean shipment) are kept with `is_lead_time_outlier = 1`. A late shipment really happened and must
count against OTIF, but a one-off disruption shouldn't permanently inflate safety stock.

## Quality gates

| Gate | Where |
|---|---|
| Every cleaning rule logs the rows it affected | `etl.QualityLog` -> `reports/data_quality_report.md` |
| Inventory balance equation `opening + received - shipped = closing` | `etl.validate_inventory` (raises) |
| No unmatched dimension keys | `schema.build_fact_shipments` (raises) |
| Foreign keys and CHECK constraints | `sql/01_schema.sql` + `PRAGMA foreign_key_check` |
| SQL results equal pandas results | `tests/test_pipeline.py` |
| Planted bottlenecks are recovered | `tests/test_pipeline.py` |
| CI on every push and PR | `.github/workflows/ci.yml` |

## Scaling the design

The same design carries over to production volumes with these swaps:

| Here | At scale |
|---|---|
| CSV extract | ERP/WMS API or CDC feed into a data lake (ADLS) |
| Pandas | PySpark / Databricks, or dbt models in the warehouse |
| SQLite | Azure SQL / Synapse / Snowflake (DDL is ANSI apart from types) |
| CSV import into Power BI | DirectQuery or incremental refresh partitioned on `order_date_key` |
| `pipeline.py` | Orchestrated in Azure Data Factory / Airflow with the same quality gates as tasks |
