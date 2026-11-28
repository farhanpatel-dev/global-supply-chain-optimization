# Methodology

Why each analytical choice was made, and what the alternatives were.

## 1. ETL

**Read every column as text.** `pd.read_csv(dtype=str)` stops pandas guessing types. Otherwise
`$1,234.50` makes the whole column `object`, IDs like `00123` lose their leading zeros, and mixed
date formats get silently misparsed. Types are then set column by column with explicit rules.

**Standardize before de-duplicating.** A re-sent EDI message can differ only in casing
(`dc-lax` vs `DC-LAX`). Drop duplicates first and those survive. The order is trim -> upper-case
keys -> map synonyms -> then `drop_duplicates()`, which caught all 1,065 duplicates (799 exact +
266 near).

**Mixed date formats.** Each column is parsed twice with explicit formats (`%Y-%m-%d`, then
`%d-%b-%Y`) and coalesced. I avoided `dayfirst`/inference on purpose: `03-05-2024` is ambiguous,
and a wrong guess shifts lead times by months without raising any error.

**Validation rules (drop + count):**

| Rule | Why it is an error, not an outlier |
|---|---|
| SKU not in master | orphan foreign key, can't be attributed to a product |
| qty <= 0 | not a purchase |
| delivery < order | physically impossible |
| lead time > 180 days | longer than any route allows; it matches a year typo |
| delivery after the extract date | can't be in the past |
| no delivery date although promised > 30 days before extract | lost record; truly open orders are recent |

Each row is counted under the first rule it fails, so the counts add up to the rows removed.

## 2. Lead-time outlier detection

**Per route, not globally.** Ocean lead times average ~39 days and air ~14. A global test would
flag all ocean freight and miss a 30-day air shipment, which is far more abnormal. Grouping is by
route (origin port -> DC -> mode); routes with fewer than 30 deliveries fall back to their mode.

**Two tests, both must agree:**
* *IQR fence*: outside [Q1 - 1.5·IQR, Q3 + 1.5·IQR]. Simple and distribution-free, but lead times
  are right-skewed, so on its own it flags 717 lines, many of them just the normal long tail.
* *Modified z-score*: 0.6745·|x - median| / MAD > 3.5 (Iglewicz & Hoaglin). It uses the median
  and MAD, so the outliers it is trying to find don't distort it. It flags 278.
* *Consensus*: 275 lines (0.55% of deliveries), averaging 48.6 days against 33.4 for the rest.

**Why not the plain z-score?** Mean and standard deviation are themselves pulled by the outliers
(masking), and the ±3σ rule assumes normality, which skewed lead times don't satisfy.

**What happens to outliers:** they stay in OTIF (the shipment really was late) and are excluded
from σLT for safety stock. Including them raises total safety stock by 1.4% ($16.35M -> $16.58M).
That's a modest effect here because routes are large. On thin routes one bad shipment can double
σLT.

## 3. OTIF

* **Line level**, not order level. Each PO line is one SKU to one DC, the unit a planner acts on.
* **On time** = delivered on or before the promised date (0-day tolerance; configurable in
  `config.py`). Early counts as on time, which is the common convention. Some companies also
  penalise early arrivals because of receiving capacity.
* **In full** = qty delivered >= qty ordered. Over-shipment counts as in full.
* **Denominator** = delivered lines. Open lines are excluded. 35 open lines are already past
  their promise date and are reported separately so they aren't hidden.
* **Measurement window edge.** A line due *after* the data cutoff appears in the data only if it
  arrived early, so those months look nearly perfect (Jan 2026 shows ~92% OTIF from 181 lines).
  The effect on headline OTIF is 0.08 points (70.13% vs 70.05%), so the KPI keeps them, but
  monthly charts stop at the cutoff month. In production I'd add an `is_due_by_cutoff` flag and
  restrict OTIF to it.
* **Time bucket** = promised date, so a line counts in the month it was due. Measured by delivery
  date instead, late lines move into later months and a disruption looks smaller and later than
  it was.
* Unit fill rate (98.9%) is reported next to line in-full (95.0%). A 97%-filled line fails
  in-full, but it hardly dents unit fill. Both views matter: customers feel lines, finance feels
  units.

## 4. Inventory turnover

`Turnover = COGS × (52 / weeks in period) / average inventory value`

* **COGS** at unit cost, not sales value, so numerator and denominator are both at cost.
* **Average** inventory, not closing inventory. One snapshot can be distorted by a big receipt.
* **Annualised**, so a quarter's turnover compares with a year's.
* **Days of inventory** = 365 / turnover.

## 5. Safety stock

```
SS  = Z · √( LT · σd²  +  d² · σLT² )
ROP = d · LT + SS
```

* This form combines **demand variability during lead time** (`LT·σd²`) and **lead-time
  variability at average demand** (`d²·σLT²`), assuming the two are independent. With only
  `Z·σd·√LT` the model would ignore supplier reliability, which is the problem this dataset is
  about.
* σd is derived from weekly demand: σdaily = σweekly / √7, which assumes days are independent.
* **Z by ABC class**: A 98%, B 95%, C 90%. A items carry 80% of consumption value, so a stockout
  there costs the most. C items are cheap to hold, but they are numerous and low-volume, so a
  lower service level is accepted.
* **Target average inventory** = SS + cycle stock (half the order quantity, d × 11-day review
  period / 2). Comparing it with the actual average on-hand over the last 13 weeks classifies each
  SKU-DC as Understocked (< SS), Overstocked (> 1.5 × target) or Healthy.

**Known limitations, and how I'd extend it:**
* σd includes seasonality (Q4 peak), which overstates random variability. Better: σ of forecast
  error, or seasonal safety stock by quarter.
* Normal distribution assumed for lead-time demand. For slow movers, Poisson or empirical
  bootstrap is better.
* Measured demand is real demand here (the WMS records unfilled demand). In real data stockouts
  censor demand and need adjusting.
* Single-echelon: each DC is optimised alone. A multi-echelon model could pool safety stock at a
  regional hub.

## 6. Validating the analysis against ground truth

Because the data is generated, four effects with known size are planted. The tests check that
the pipeline finds them:

| Planted | Detected by | Test |
|---|---|---|
| Two Hai Phong suppliers with production delays | lowest two suppliers by OTIF | `test_planted_supplier_delays_are_the_worst` |
| LAX ocean congestion Jul-Oct 2024 | LAX ocean on-time < others - 30 pts | `test_lax_congestion_visible` |
| One carrier short-ships 15% of lines | lowest carrier by in-full | `test_planted_carrier_has_lowest_in_full` |
| Q4 demand peak | seasonality in demand, σd | (visible in inventory data) |

The tests also check that the SQL and pandas KPIs match to 6 decimal places. The DAX measures use
the same definitions and are checked by hand against the same numbers (step 6 of the Power BI
build guide). When separate implementations agree, a definition bug in one of them shows up as a
mismatch.
