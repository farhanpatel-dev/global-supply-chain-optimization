# Findings and recommendations

Scope: 50,279 delivered purchase-order lines (Jan 2024 - Dec 2025), 36 suppliers, 8 DCs, 257
routes, plus 104 weeks of inventory for 802 SKU-DC pairs. Numbers are from
`python -m supply_chain.pipeline` (seed 42).

## 1. Service level: OTIF is 70.1% against a 95% target

| KPI | Value |
|---|---:|
| OTIF | 70.1% |
| On time | 73.8% |
| In full | 95.0% |
| Unit fill rate | 98.9% |
| Average lead time | 33.4 days |
| Average delay when late | 3.4 days |

**Lateness, not short shipment, is the main problem.** Of 15,018 OTIF failures:

| Reason | Lines | Share of failures |
|---|---:|---:|
| Late only | 12,502 | 83% |
| Short only | 1,861 | 12% |
| Late and short | 655 | 4% |

88% of failures involve lateness. Fixing in-full alone would lift OTIF by at most 3.7 points.

![Supplier bottlenecks](figures/supplier_bottlenecks.png)

## 2. Bottlenecks

### 2a. Two suppliers at Hai Phong (Vietnam)

* SUP-010 and SUP-012 have OTIF of **50%** and **53%**, against 70% company-wide. When they are
  late, it is by 7-8 days on average (company: 3.4).
* They supply 4.0% of lines but 6.5% of all failures. Their four Hai Phong routes are the **four
  worst routes in the network** (on time 48-57%).
* The problem is between order and ship (production), not in transit. Their transit time
  (25-29 days) is the same as the Ho Chi Minh City suppliers' (27-28 days), but their
  order-to-ship time is several days longer and much more variable.

**Action:** supplier development review covering capacity and order acknowledgement; add their
real lead-time variance to safety stock now (the model already does this per SKU-DC); qualify a
second source for their A-class SKUs.

### 2b. Port congestion at Los Angeles, Aug-Nov 2024

![LAX congestion](figures/lax_congestion.png)

* Ocean freight into DC-LAX went from ~75% on time to **0.4-3%** for lines due Sep-Nov 2024,
  while every other DC stayed at ~77%. Company OTIF dipped to 63%.
* It was temporary. LAX recovered by December 2024 and has been in line since.
* Freight cost on affected lines was 25% higher (congestion surcharges).

**Action:** a congestion playbook. When port dwell times rise, re-route Asia -> US ocean freight
to Newark or another West Coast port, pull orders forward by the expected extra delay (~10 days),
and temporarily raise safety stock for LAX-served SKUs. The monthly DC x month on-time heatmap
in Power BI is the early-warning view.

### 2c. One carrier short-ships

| Carrier | Lines | In full |
|---|---:|---:|
| Meridian Ocean Freight | 8,998 | **85.3%** |
| Other ocean carriers | 29,046 | 97.0% |
| Air carriers | 5,037 | 97.6-98.2% |

* Meridian carries 18% of lines but causes **52% of all in-full failures**.
* Bringing it to its peers' level would add about **+2 points of OTIF** (upper bound: on-time
  lines it short-shipped would become OTIF).

**Action:** raise it at the quarterly business review with this scorecard; tie part of the rate
to in-full performance; shift volume to Bluewater / Pacific Crest on the lanes where they
compete.

### 2d. Systemic: promise dates are set at the average lead time

Even on healthy lanes, about one line in four arrives late. Promise dates are quoted as average
production plus average transit plus a 1-2 day buffer, so any shipment slower than average plus
a day or two misses its date. That makes it a planning problem more than a supplier problem.

**Action:** quote promise dates from the route's lead-time distribution (for example the 85th
percentile; the `Lead Time P90 (days)` measure shows the idea) instead of its mean, and measure suppliers against
those.

## 3. Inventory

| KPI | Value |
|---|---:|
| Inventory turnover | 13.6x per year |
| Days of inventory | 27 |
| Average inventory value | $36.2M |
| Stockout rate | 1.5% of SKU-DC-weeks |
| Lost sales | 183,761 units |

* Turnover is similar across categories (12.9x Industrial Parts to 14.3x Health & Beauty).
* **C-class items stock out most** (1.76% vs 1.47% for A). They have the lowest service-level
  target and are often slow, lumpy movers.

![Stock status](figures/stock_status.png)

## 4. Safety stock: rebalance rather than buy

With the safety stock model (Z by ABC class, demand and lead-time variability):

* **128 SKU-DC pairs are below safety stock.** They averaged 1.8 stockout weeks in the last
  quarter, against 0.3 for healthy pairs, so the model flags exactly the pairs that are hurting.
* **459 pairs hold more than 1.5x their target**, $20.4M of inventory above target in total.
  The shortfall on understocked pairs is only $2.8M.
* Total recommended safety stock is $16.3M. Excluding lead-time outliers from σLT keeps it 1.4%
  lower than including them would.

**Action:** cut order quantities on overstocked pairs until they reach target (frees cash and
lifts turnover), use reorder points from `fact_inventory_policy` for understocked pairs, and
review service levels with the what-if slider in Power BI. Going from 95% to 98% on B items, for
example, has a visible cost.

## 5. Impact summary

| Initiative | Metric | Estimated effect |
|---|---|---|
| Fix Meridian in-full | OTIF | +2.0 pts |
| Fix Hai Phong suppliers to company average | OTIF | +0.8 pts |
| Distribution-based promise dates | On time | largest lever; brings the measured on-time rate toward the chosen percentile (e.g. 85%) |
| Congestion playbook | OTIF in disruption months | avoids a ~7 pt dip like Q3 2024 |
| Rebalance inventory to model targets | Working capital | up to $20.4M freed; fewer stockouts on 128 pairs |

*Effects are estimated one at a time and don't simply add up.*
