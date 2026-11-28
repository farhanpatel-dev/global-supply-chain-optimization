# Global Supply Chain Optimization

**Power BI · Python (Pandas) · SQL · DAX**

An end-to-end analytics project on the inbound supply chain of a company that buys from 36
suppliers in 14 countries and stocks 8 distribution centres on four continents. A Pandas ETL
pipeline cleans **54,000+ raw logistics records**, detects lead-time outliers, and loads a **star
schema** that feeds a Power BI report. **DAX measures** track **On-Time In-Full (OTIF)** and
**Inventory Turnover**, and a **standard-deviation safety stock model** sets the buffer for each
SKU at each DC.

![Global shipping routes](docs/figures/dashboard/07_route_map_on_time.png)

## Headline results

| | |
|---|---|
| **OTIF** | **70.1%** against a 95% target (on time 73.8%, in full 95.0%) |
| **Why lines fail** | 88% of OTIF failures involve lateness; short shipments cause the other 12% |
| **Bottleneck 1** | Two Vietnamese suppliers shipping from Hai Phong: OTIF 50-53%, the four worst routes in the network |
| **Bottleneck 2** | Port congestion at Los Angeles: ocean on-time fell from ~75% to under 5% for Sep-Nov 2024 |
| **Bottleneck 3** | One ocean carrier makes up 18% of lines but 52% of all in-full failures |
| **Inventory** | Turnover 13.6x (27 days of stock), 1.5% of SKU-DC-weeks stocked out |
| **Safety stock** | 128 SKU-DC pairs sit below safety stock while others hold **$20.4M above target**: rebalance rather than buy more |

Full write-up: [docs/FINDINGS.md](docs/FINDINGS.md).

## Dashboard

The Streamlit dashboard (`streamlit run dashboard/app.py`) has five tabs: Overview, Bottlenecks,
Shipping routes, Inventory & safety stock, and Data. Filters for year, DC, mode and category
apply across all tabs. Every chart lives in `dashboard/charts.py`, and
`python scripts/export_dashboard_plots.py` exports them to `docs/figures/dashboard/` (plus an
interactive `route_map.html`).

| | |
|---|---|
| ![OTIF trend](docs/figures/dashboard/01_otif_trend.png) | ![Failure reasons](docs/figures/dashboard/02_failure_reasons.png) |
| ![Supplier bottlenecks](docs/figures/dashboard/04_supplier_bottlenecks.png) | ![Carrier in-full](docs/figures/dashboard/05_carrier_in_full.png) |
| ![DC x month heatmap](docs/figures/dashboard/06_dc_month_heatmap.png) | ![Lead time by mode](docs/figures/dashboard/03_lead_time_by_mode.png) |
| ![Turnover by category](docs/figures/dashboard/09_turnover_by_category.png) | ![Stockout by ABC](docs/figures/dashboard/10_stockout_by_abc.png) |
| ![Stock status](docs/figures/dashboard/11_stock_status.png) | ![Cost of service](docs/figures/dashboard/12_safety_stock_curve.png) |

## Architecture

```
 ERP purchase-order extract  ┐                       ┌─> data/processed/*.csv ──> Power BI (DAX measures)
 (54k rows, messy)           │   Pandas ETL           │
                             ├─> clean · validate ──> star schema ──> SQLite warehouse ──> SQL KPI queries
 WMS weekly inventory export │   dedupe · outliers    │
 (83k rows)                  ┘   derive OTIF flags    └─> safety stock model ──> Streamlit dashboard + map
```

| Layer | Where |
|---|---|
| Data generation (synthetic, seeded, with planted bottlenecks and injected defects) | `src/supply_chain/generate_data.py` |
| ETL: standardize, parse, dedupe, validate, derive, outlier flagging, imputation | `src/supply_chain/etl.py` |
| Star schema: 6 dimensions, 3 facts, surrogate keys | `src/supply_chain/schema.py`, `sql/01_schema.sql` |
| Safety stock, reorder point, ABC service levels | `src/supply_chain/inventory.py` |
| KPI definitions (pandas twin of the DAX) | `src/supply_chain/kpis.py` |
| SQL KPI queries | `sql/02_kpi_queries.sql` |
| DAX measures, theme, step-by-step report build | `powerbi/` |
| Interactive dashboard with global route map | `dashboard/app.py`, `dashboard/charts.py` |
| Static export of every dashboard chart | `scripts/export_dashboard_plots.py` |
| Tests: unit + integration (SQL = pandas, planted effects recovered) | `tests/` |

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -e ".[app,dev]"

python -m supply_chain.pipeline   # generate -> ETL -> star schema -> SQLite -> reports (~10 s)
pytest -q                         # 19 tests
streamlit run dashboard/app.py    # interactive dashboard
```

Then build the Power BI report from `data/processed/` with
[powerbi/POWERBI_BUILD_GUIDE.md](powerbi/POWERBI_BUILD_GUIDE.md).

## Star schema

```
                 dim_date (role-playing: order / promised / delivery / snapshot)
                    │
 dim_supplier ──┐   │   ┌── dim_carrier
 dim_product ───┼── fact_shipments ──┼── dim_route (origin port → DC, mode, lat/lon)
 dim_warehouse ─┘   (PO line grain)  │
                                     │
 dim_product ───┬── fact_inventory_weekly (SKU × DC × week, semi-additive stock)
 dim_warehouse ─┘── fact_inventory_policy (SKU × DC: safety stock, ROP, status)
```

Details: [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Key definitions

* **OTIF** = lines delivered on or before the promised date **and** with qty delivered ≥ qty
  ordered, divided by delivered lines. Bucketed by promised date.
* **Inventory turnover** (annualised) = COGS × (52 / weeks) ÷ average weekly inventory value.
* **Safety stock** = Z × √(LT × σd² + d² × σLT²); reorder point = d × LT + SS; Z from the ABC
  service level (A 98%, B 95%, C 90%).
* **Lead-time outlier** = flagged by both the IQR fence and the modified z-score (MAD) within its
  route. Kept for OTIF, excluded from σLT.

Why each choice was made: [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

## About the data

Multi-supplier logistics data is confidential, so the dataset is generated (`seed=42`,
reproducible). The generator copies the shape of a real ERP/WMS extract: mixed date formats,
currency strings, mode synonyms, duplicate EDI messages, orphan keys and typo'd dates. It also
plants four known effects, so the analysis can be checked against ground truth. The tests confirm
that the pipeline finds every one of them.

## Repository layout

```
├── src/supply_chain/      Python package (generator, ETL, schema, inventory, KPIs, pipeline)
├── sql/                   DDL + named KPI queries
├── powerbi/               measures.dax, theme.json, build guide
├── dashboard/             Streamlit app + shared Plotly charts
├── scripts/               chart export
├── tests/                 pytest suite
├── reports/               generated KPI summary, scorecards, data quality report
└── docs/                  architecture, methodology, data dictionary, findings, interview guide
```
