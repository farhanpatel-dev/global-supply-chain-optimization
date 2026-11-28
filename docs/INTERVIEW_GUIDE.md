# Interview guide: Global Supply Chain Optimization

How to explain this project in an interview, from a 30-second pitch to deep technical follow-ups.
All numbers come from the pipeline run with seed 42.

---

## 1. The 30-second pitch

> "I built an end-to-end supply chain analytics project for a company buying from 36 suppliers in
> 14 countries into 8 distribution centres. A Python/Pandas ETL pipeline cleans about 54,000 raw
> purchase-order records, including outlier detection on lead times. The clean data loads into a
> star schema that feeds a Power BI report. I wrote DAX measures for On-Time In-Full and inventory
> turnover, and a safety stock model based on the standard deviation of demand and lead time.
> OTIF was 70% against a 95% target. I traced the gap to three bottlenecks: two suppliers at one
> Vietnamese port, a port-congestion event at Los Angeles, and one carrier causing half of all
> short shipments. The safety stock model showed $20M of excess stock sitting alongside 128
> understocked SKU-locations, so the answer was rebalancing, not buying more."

## 2. The 2-minute walkthrough (follow the data)

1. **Problem.** Leadership sees service levels slipping and inventory rising, both at once. They
   want to know where deliveries fail and how much stock is actually needed.
2. **Data.** An ERP purchase-order extract (54,363 rows) and a weekly WMS inventory export (83,408
   rows), plus product, supplier, warehouse and carrier masters.
3. **ETL in Pandas.** Standardize -> parse -> de-duplicate -> validate -> derive -> flag outliers
   -> impute. 1,065 duplicates and 605 invalid records removed, every rule logged. Lead-time
   outliers are flagged per route, using IQR and MAD together.
4. **Model.** A star schema with 6 dimensions and 3 facts: shipments at PO-line grain, a weekly
   inventory snapshot, and an inventory policy table. The date dimension is role-playing.
5. **Measures.** DAX for OTIF, on-time, in-full, fill rate, turnover (annualised, semi-additive),
   stockout rate, safety stock with a what-if service-level slider.
6. **Findings.** OTIF 70.1%; 88% of failures are lateness; three named bottlenecks; inventory is
   misallocated, not short.
7. **Recommendations.** Supplier development + second source, a congestion playbook, a carrier
   scorecard, promise dates from lead-time percentiles, and rebalancing to model targets.

## 3. Resume bullets mapped to evidence

| Resume bullet | What I actually did | Where to point |
|---|---|---|
| *Built a Python (Pandas) ETL pipeline to clean 50,000+ logistics records, including outlier detection for lead time analysis.* | 54,363 raw rows -> 52,693 clean lines. Mixed date formats, currency strings, mode synonyms, EDI duplicates, orphan keys, impossible dates. Per-route IQR + modified z-score consensus flags 275 outliers | `src/supply_chain/etl.py`, `reports/data_quality_report.md` |
| *Designed a star schema in Power BI integrating inventory and supplier data, using standard deviation for safety stock optimization.* | 3 facts, 6 dims, surrogate keys, role-playing dates. SS = Z·√(LT·σd² + d²·σLT²) per SKU-DC with ABC service levels | `src/supply_chain/schema.py`, `sql/01_schema.sql`, `src/supply_chain/inventory.py` |
| *Developed DAX measures for On-Time In-Full (OTIF) rate and Inventory Turnover, identifying fulfillment bottlenecks.* | 50+ measures, including OTIF by promised date, USERELATIONSHIP variants, failure-share bottleneck score, annualised semi-additive turnover | `powerbi/measures.dax` |
| *Built dynamic dashboards of global shipping routes.* | Route map (origin port -> DC lines, width = volume, colour = on-time), synced slicers, drill-through supplier page, what-if service level | `powerbi/POWERBI_BUILD_GUIDE.md`, `dashboard/app.py` |

## 4. STAR story

* **Situation:** a company with a global inbound network was missing its 95% OTIF target while
  inventory value kept rising, and nobody could say which suppliers, lanes or carriers were
  responsible.
* **Task:** build a reliable data foundation and a reporting layer that (1) measures OTIF and
  turnover consistently, (2) finds the bottlenecks, and (3) recommends safety stock levels.
* **Action:** a Pandas ETL with logged data-quality rules and lead-time outlier detection; a
  star schema; DAX measures; a standard-deviation safety stock model by ABC class; dashboards
  including a global route map. I cross-checked the KPIs between Python and SQL with automated
  tests.
* **Result:** OTIF measured at 70.1%, with 88% of failures traced to lateness. Three bottlenecks
  identified: Hai Phong suppliers at 50-53% OTIF, LAX congestion dropping ocean on-time to <5%
  for three months, and a carrier responsible for 52% of in-full failures. Fixing the carrier
  alone is worth about +2 OTIF points. The safety stock model flagged 128 understocked pairs and
  $20.4M of excess inventory to rebalance.

---

## 5. Technical deep dives

### 5.1 ETL: walk through it step by step

1. **Read as text** (`dtype=str`), so pandas can't guess types and lose information.
2. **Standardize**: strip whitespace, upper-case IDs, map `Sea/OCEAN/sea freight -> Ocean`,
   match carrier names case-insensitively to the master, blank -> `Unknown`.
3. **Parse**: dates with two explicit formats coalesced (`%Y-%m-%d`, `%d-%b-%Y`). I never let
   pandas infer day-first, because ambiguous dates fail silently. Money: regex strip `$`, `,`.
4. **De-duplicate** *after* standardizing, so `dc-lax` vs `DC-LAX` copies are caught.
5. **Validate**: orphan SKU, qty <= 0, delivery < order, lead time > 180 days, future
   delivery, lost delivery record. Each row is counted under its first failing rule.
6. **Derive**: lead time, transit, delay, `is_on_time`, `is_in_full`, `is_otif`, fill rate.
   Flags are NULL for open lines, so they drop out of averages instead of counting as failures.
7. **Outliers**: per route, IQR and MAD must agree.
8. **Impute**: missing freight = route median cost per unit × qty, flagged `freight_imputed`.
9. **Inventory check**: opening + received - shipped = closing for every row, else the pipeline
   stops.

### 5.2 Outlier detection: likely follow-ups

* **Why per route?** Ocean ~39 days, air ~14. Globally, every ocean shipment looks long and a
  30-day air shipment looks normal. The comparison has to be like for like.
* **Why two methods?** IQR alone flagged 717 lines because lead times are right-skewed, so the
  normal long tail gets caught. Modified z-score (median/MAD) is robust and flagged 278. Requiring
  both gave 275, the clearly abnormal ones (mean 48.6 days vs 33.4).
* **Why not a regular z-score?** The mean and SD are inflated by the very outliers you're looking
  for (masking), and it assumes a normal distribution.
* **Do you delete outliers?** No. They really happened and count against OTIF. They are excluded
  only from σLT for safety stock, so a one-off event doesn't permanently inflate buffers.
  Including them would raise safety stock 1.4% overall, and much more on individual lanes (e.g.
  SKU-10010 at Chicago: 194 -> 216 units).
* **How would you handle a sustained shift, like congestion?** Outlier flags catch one-off
  events. A level shift needs change-point detection or a rolling window, and safety stock should
  then use the recent σLT.

### 5.3 Star schema

* **Facts and grains:** `fact_shipments` = one PO line; `fact_inventory_weekly` = SKU × DC ×
  week; `fact_inventory_policy` = SKU × DC.
* **Dimensions:** date, product, supplier, warehouse, carrier, route.
* **Why a star and not one flat table?** Smaller model (integer keys compress well in VertiPaq),
  simple one-directional filter paths, and shared dimensions (one product slicer filters OTIF and
  inventory together). Facts at different grains stay separate, so nothing double-counts.
* **Role-playing date:** shipments have order, promised, ship and delivery dates. Promised is the
  active relationship; the others are inactive and used through `USERELATIONSHIP`.
* **Surrogate keys:** integer, stable even if the source renumbers. Key 0 = Unknown carrier, so
  there are no orphan facts.
* **Semi-additive measure:** inventory on hand sums across products but not across weeks.
* **Snowflake?** I kept it a pure star. Supplier region sits in `dim_supplier` instead of a
  separate region table, because Power BI performs and reads better that way.

### 5.4 DAX you should be able to explain line by line

**OTIF %**
```DAX
OTIF Lines = CALCULATE ( [Delivered Lines], fact_shipments[is_otif] = 1 )
OTIF %     = DIVIDE ( [OTIF Lines], [Delivered Lines] )
```
* `CALCULATE` changes the filter context: it adds `is_otif = 1` on top of whatever the slicers
  and visual already filter.
* `DIVIDE` instead of `/` returns BLANK on divide-by-zero (an empty month), not an error.
* Ratio of sums, not average of ratios. Averaging monthly OTIF % would weight a 50-line month
  the same as a 3,000-line month.

**Using an inactive relationship**
```DAX
OTIF % (by Delivery Date) =
CALCULATE ( [OTIF %], USERELATIONSHIP ( fact_shipments[delivery_date_key], dim_date[date_key] ) )
```

**Bottleneck score**
```DAX
Share of OTIF Failures (Supplier) =
DIVIDE ( [OTIF Failures], CALCULATE ( [OTIF Failures], ALLSELECTED ( dim_supplier ) ) )
```
`ALLSELECTED` removes the supplier filter coming from the row of the visual but keeps the
slicers, so the denominator is "all failures in what the user selected". `ALL` would ignore the
slicers too.

**Inventory turnover (semi-additive, annualised)**
```DAX
Avg Inventory Value =
AVERAGEX ( VALUES ( fact_inventory_weekly[snapshot_date_key] ),
           CALCULATE ( SUM ( fact_inventory_weekly[inventory_value_usd] ) ) )

Inventory Turnover =
DIVIDE ( [COGS] * DIVIDE ( 52, [Weeks in Context] ), [Avg Inventory Value] )
```
* `AVERAGEX` iterates over weeks. `CALCULATE` inside it triggers **context transition**, so each
  iteration sums inventory for that one week across all SKUs and DCs. Then it averages those
  weekly totals.
* A plain `SUM(inventory_value_usd)` over a year would add 52 snapshots together, about 52x too
  high.
* `52 / weeks` annualises, so a quarter and a year compare directly.

**What-if safety stock**
```DAX
Safety Stock Value @ Selected SL =
VAR _z = NORM.S.INV ( [Selected Service Level] )
RETURN SUMX ( fact_inventory_policy,
    fact_inventory_policy[unit_cost_usd] * _z *
    SQRT ( fact_inventory_policy[lt_avg] * fact_inventory_policy[sigma_d] ^ 2
         + fact_inventory_policy[d_avg] ^ 2 * fact_inventory_policy[lt_std] ^ 2 ) )
```
`NORM.S.INV` turns the service level into Z, and `SUMX` computes safety stock row by row (it is
non-linear, so you can't apply the formula to totals).

**Measure vs calculated column:** columns are computed at refresh, stored, and evaluated row by
row (good for slicing or grouping, e.g. a lead-time bucket). Measures are computed at query time
in the current filter context (good for ratios and anything that must respond to slicers). OTIF
% has to be a measure.

### 5.5 Safety stock with a worked example

Formula: `SS = Z × √(LT × σd² + d² × σLT²)`, `ROP = d × LT + SS`

**SKU-10010 (Drive Belt), DC Chicago, A-class (98% → Z = 2.054):**

| Input | Value |
|---|---|
| d (avg daily demand) | 32.9 units |
| σd (daily demand SD) | 14.5 |
| LT (avg lead time) | 14.6 days |
| σLT (lead time SD, outliers excluded) | 2.32 days |

* Demand-variability term: 14.6 × 14.5² ≈ 3,079
* Lead-time-variability term: 32.9² × 2.32² ≈ 5,801
* SS = 2.054 × √8,880 ≈ 2.054 × 94.2 ≈ **194 units**
* ROP = 32.9 × 14.6 + 194 ≈ **674 units** (reorder when stock falls to 674)
* Actual average on hand was 117, below SS, with 3 stockout weeks last quarter. The model
  flags it correctly.
* Here lead-time variability contributes more than demand variability. That's the case for
  supplier reliability: cutting σLT reduces safety stock directly.

**Follow-ups:**
* *Why ABC service levels?* A items are 80% of consumption value, so their stockouts cost the
  most. Raising C items to 98% would add a lot of stock for little value. Z goes from 1.28 (90%)
  to 2.05 (98%), +60% safety stock.
* *Assumptions?* Normally distributed demand over lead time, demand and lead time independent,
  σd includes seasonality (it overstates the buffer, so I'd use forecast error in production).
* *Cycle service level vs fill rate?* Z here gives the probability of no stockout per cycle. A
  fill-rate target (share of units served) needs the loss function; I'd mention it as an
  extension.

### 5.6 OTIF definition choices (shows business sense)

* **Line level**, because each line is one SKU to one DC.
* **Early = on time** (configurable; some retailers penalise early deliveries because of dock
  capacity).
* **In full = 100% of qty.** Unit fill rate (98.9%) is shown next to it, because a 97% fill fails
  OTIF but barely dents unit availability.
* **Bucketed by promised date.** A line due in March counts in March even if it arrives in April.
  Bucketing by delivery date shifts failures into later months and hides the timing of a
  disruption.
* **Open lines excluded**, but 35 already past due are reported, so nothing is hidden.

### 5.7 SQL you might be asked to write

*Supplier OTIF ranking with share of failures* (in `sql/02_kpi_queries.sql`):
```sql
WITH base AS (
  SELECT s.supplier_id, f.is_otif
  FROM fact_shipments f JOIN dim_supplier s ON s.supplier_key = f.supplier_key
  WHERE f.status = 'DELIVERED'
)
SELECT supplier_id,
       COUNT(*) AS lines,
       AVG(is_otif * 1.0) AS otif_rate,
       SUM(1 - is_otif) * 1.0 / SUM(SUM(1 - is_otif)) OVER () AS share_of_failures
FROM base GROUP BY supplier_id ORDER BY otif_rate;
```
*Inventory turnover*: aggregate to week first (`SUM` per snapshot), then `AVG` across weeks.
Again semi-additive.

*Sample SD of lead time without STDEV* (SQLite has no STDEV): window `AVG() OVER (PARTITION BY
mode)`, then `SQRT(SUM((x - m)^2) / (n - 1))`.

---

## 6. Question bank

### About the project
1. **Where does the data come from?** Real multi-supplier logistics data is confidential, so I
   generated a realistic dataset with a seeded generator. It matches the shape of real ERP/WMS
   extracts, including their defects. I also planted known bottlenecks, which let me prove the
   analysis finds them; on real data you can't check against ground truth. *(Say this up front.
   It reads as rigour, not a weakness.)*
2. **What was the hardest part?** Picking definitions. OTIF can be defined five ways (line vs
   order, early or not, promised vs delivery bucket) and each gives a different number. I wrote
   the definitions down, then implemented them identically in Python, SQL and DAX, and tested
   that Python and SQL agree.
3. **What would you do with more time?** Forecast-error-based σd, a supplier risk score, a
   multi-echelon inventory model, and incremental refresh with a real ERP connection.
4. **How did you validate your numbers?** Logged row counts per rule, an inventory balance
   equation, foreign-key checks, pandas-vs-SQL tests, and planted-effect tests (19 pytest tests,
   run in CI).
5. **What is the business impact?** About +2 OTIF points from the carrier fix, +0.8 from the
   Hai Phong suppliers, the biggest lever being promise dates set from lead-time percentiles, and
   up to $20.4M of working capital from rebalancing.

### Data and Python
6. **How do you handle missing values?** It depends on why they are missing. A missing delivery
   date on a recent order means the order is open (kept). On an old order it is a lost record
   (dropped). Missing freight is imputed from the route median and flagged. A missing carrier
   becomes Unknown so the line still joins.
7. **`drop_duplicates` subtleties?** Standardize first; decide what counts as "the same" (all
   columns vs business key). I did both and logged both.
8. **Why not delete outliers?** See 5.2: they are real events.
9. **IQR vs z-score vs MAD?** IQR: simple, distribution-free, sensitive to skew. Z-score: assumes
   normality, suffers from masking. MAD: robust. I used IQR + MAD consensus.
10. **How would this scale to 50M rows?** Same logic in PySpark or dbt; partition by order
    month; incremental loads; Power BI incremental refresh on `order_date_key`.

### SQL and modelling
11. **Fact vs dimension?** Facts are events/measurements at a grain (numeric, additive). Dimensions
    are descriptive context you filter and group by.
12. **What is grain and why state it first?** The level of one fact row. Mixing grains (PO lines
    with weekly snapshots) double-counts.
13. **Additive / semi-additive / non-additive?** Freight cost: additive. Inventory on hand:
    semi-additive (not over time). OTIF %: non-additive (recompute from counts).
14. **Star vs snowflake?** Star for Power BI: fewer joins, simpler filter propagation, better
    compression.
15. **Slowly changing dimensions?** If a supplier moved country or a product changed category,
    I'd use SCD Type 2 (valid_from/valid_to and a new surrogate key) so history stays attributed
    correctly.

### Power BI and DAX
16. **CALCULATE in one sentence?** It evaluates an expression in a modified filter context, and
    it is the only function that changes filter context.
17. **Context transition?** When `CALCULATE` runs inside a row context (e.g. inside `SUMX` /
    `AVERAGEX`), the current row becomes a filter. My `Avg Inventory Value` relies on this.
18. **ALL vs ALLSELECTED vs REMOVEFILTERS?** ALL/REMOVEFILTERS ignore all filters on the
    table/column; ALLSELECTED keeps the outer (slicer) filters and removes the visual's own.
19. **Why mark a date table?** It enables time intelligence (`SAMEPERIODLASTYEAR`,
    `DATESINPERIOD`) and guarantees a contiguous calendar.
20. **Bidirectional relationships?** I avoided them. They cause ambiguity and slow performance;
    single-direction many-to-one is enough in a star.
21. **How did you make the dashboards dynamic?** Synced slicers, a field-value conditional colour
    measure (`OTIF Colour`), drill-through to supplier detail, a what-if service-level parameter,
    and a route map whose width and colour are measures, so they react to every filter.
22. **Map visual for routes?** The built-in map plots points only. I used the Flow Map custom
    visual for origin-destination lines (Azure Maps bubbles as fallback). The Streamlit companion
    uses Plotly `Scattergeo` lines.
23. **Performance tuning?** Integer keys, hidden key columns, measures instead of calculated
    columns, no bidirectional filters, and Performance Analyzer to spot slow visuals.
24. **Row-level security?** Role on `dim_warehouse[region]` with `USERPRINCIPALNAME()` mapped
    through a security table, so a regional manager sees only their DCs.

### Supply chain domain
25. **OTIF vs fill rate?** OTIF is line-level and binary (both on time and complete). Fill rate
    is the share of units or lines supplied. 95% in full vs 98.9% unit fill shows the difference.
26. **What is a good OTIF?** It depends on the industry: retailers like Walmart push suppliers
    toward 90%+ and fine shortfalls. Our 95% target is ambitious; 70% is clearly poor.
27. **Inventory turnover benchmark?** It varies by sector: grocery is high, industrial parts low.
    13.6x (27 days) is healthy overall. The issue here is allocation.
28. **Lead time vs transit time?** Lead time = order to delivery (supplier processing + transit).
    For the Hai Phong suppliers, transit was normal; the delay was in order-to-ship.
29. **Reorder point vs safety stock?** ROP = expected demand during lead time + SS. SS is only
    the buffer for variability.
30. **What drives safety stock most?** Service level (Z), σLT and σd. Improving supplier
    reliability (lower σLT) cuts the buffer directly; see the worked example.
31. **ABC analysis?** Pareto on consumption value: A ≈ 80% of value, B 15%, C 5%. It sets
    service levels and review frequency.
32. **Bullwhip effect?** Demand variability amplifies upstream. Sharing POS/demand data with
    suppliers and smaller, more frequent orders dampen it.

### Edge cases (good to bring up yourself)
36. **Did you find any bias in your own metric?** Yes. Lines due after the extract date are in the
    data only if they arrived early, so the last month showed ~92% OTIF. That's survivorship bias.
    It moved the headline by only 0.08 points, but I cut the monthly charts at the cutoff and
    documented it. In production I'd filter OTIF to lines due by the extract date.

### Behavioural
33. **Tell me about a time data contradicted an assumption.** I assumed stockouts meant too
    little inventory overall. The model showed $20M of excess sitting next to 128 understocked
    SKU-DCs. It was an allocation problem, so the recommendation changed from "buy more" to
    "rebalance".
34. **How would you present this to a non-technical VP?** One page: OTIF 70% vs 95%, three named
    causes with owners and actions, and one inventory number. The detail lives in the drill-through.
35. **A stakeholder disputes your OTIF number. What do you do?** Agree the definition first
    (line vs order, bucket date, tolerance), then reconcile with a specific example PO. The
    data-quality report shows exactly which rows were excluded and why.

---

## 7. Live demo script (5 minutes)

*No Power BI on the machine? Use the Streamlit dashboard (`streamlit run dashboard/app.py`), or
show the exported charts in `docs/figures/dashboard/`. They are the same figures.*

1. `python -m supply_chain.pipeline`: show it rebuild everything in ~10 s.
2. Open `reports/data_quality_report.md`: "every rule, every row count".
3. Power BI page 1: OTIF card vs target, trend line with the Q3-2024 dip.
4. Page 2: supplier table sorted by OTIF; drill through on SUP-010; carrier bar showing Meridian.
5. Page 3: route map. Filter to Ocean and Q3 2024: the Los Angeles lanes turn orange.
6. Page 4: move the service-level slider from 90% to 99% and watch safety stock value climb;
   show the understocked/overstocked split.
7. Close with: "three bottlenecks, one rebalancing opportunity, every number reproducible and
   tested."

## 8. Glossary

| Term | Meaning |
|---|---|
| OTIF | On-Time In-Full: share of lines delivered by the promised date and complete |
| Lead time | Order date to delivery date |
| Transit time | Ship date to delivery date |
| Safety stock (SS) | Buffer stock against demand and lead-time variability |
| Reorder point (ROP) | Stock level that triggers a new order: d × LT + SS |
| Cycle stock | Stock that is consumed between replenishments (≈ Q/2 on average) |
| Service level | Probability of no stockout during a replenishment cycle |
| Z-score | Standard normal value for a service level (95% → 1.645) |
| Inventory turnover | COGS / average inventory (annualised) |
| Days of inventory | 365 / turnover |
| ABC analysis | Pareto classification by consumption value |
| DC | Distribution centre |
| COGS | Cost of goods sold |
| IQR | Interquartile range (Q3 - Q1) |
| MAD | Median absolute deviation |
| Grain | What one row of a fact table represents |
| Semi-additive | Summable across some dimensions but not time |
