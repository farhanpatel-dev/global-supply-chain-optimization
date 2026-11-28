"""KPI definitions, computed on the star schema.

Every function here has a DAX twin in powerbi/measures.dax and a SQL twin in
sql/02_kpi_queries.sql; the tests check the three agree.

OTIF is measured on *delivered* lines and bucketed by the PROMISED date (the
date the line was due), which is the usual convention: a line due in March
counts toward March whether it arrived early, on time or in April.
"""

from __future__ import annotations

import pandas as pd

from . import config


def _rate(num, den):
    return float(num) / float(den) if den else float("nan")


def headline(star: dict[str, pd.DataFrame]) -> dict:
    s = star["fact_shipments"]
    inv = star["fact_inventory_weekly"]
    d = s[s["status"] == "DELIVERED"]

    weeks = inv["snapshot_date_key"].nunique()
    avg_inv_value = inv.groupby("snapshot_date_key")["inventory_value_usd"].sum().mean()
    turnover = _rate(inv["cogs_usd"].sum() * 52 / weeks, avg_inv_value)
    delivered_units = d[["qty_delivered", "qty_ordered"]].min(axis=1).sum()

    cutoff_key = int(pd.Timestamp(config.DATA_CUTOFF).strftime("%Y%m%d"))
    open_ = s[s["status"] == "OPEN"]
    return {
        "po_lines_total": int(len(s)),
        "po_lines_delivered": int(len(d)),
        "po_lines_open": int(len(open_)),
        "po_lines_open_past_due": int((open_["promised_date_key"] < cutoff_key).sum()),
        "otif_rate": _rate(d["is_otif"].sum(), len(d)),
        "on_time_rate": _rate(d["is_on_time"].sum(), len(d)),
        "in_full_rate": _rate(d["is_in_full"].sum(), len(d)),
        "unit_fill_rate": _rate(delivered_units, d["qty_ordered"].sum()),
        "avg_lead_time_days": float(d["lead_time_days"].mean()),
        "lead_time_std_days": float(d.loc[d["is_lead_time_outlier"] == 0, "lead_time_days"].std()),
        "avg_delay_when_late_days": float(d.loc[d["is_on_time"] == 0, "delay_days"].mean()),
        "freight_cost_usd": float(s["freight_cost_usd"].sum()),
        "freight_cost_per_unit_usd": _rate(s["freight_cost_usd"].sum(), s["qty_ordered"].sum()),
        "cogs_usd": float(inv["cogs_usd"].sum()),
        "avg_inventory_value_usd": float(avg_inv_value),
        "inventory_turnover": turnover,
        "days_of_inventory": _rate(365, turnover),
        "stockout_rate": _rate(inv["is_stockout"].sum(), len(inv)),
        "lost_sales_units": int(inv["lost_sales_units"].sum()),
        "otif_target": config.OTIF_TARGET,
    }


def _with_dims(star: dict[str, pd.DataFrame]) -> pd.DataFrame:
    s = star["fact_shipments"]
    d = s[s["status"] == "DELIVERED"].copy()
    dims = [("dim_supplier", "supplier_key", ["supplier_id", "supplier_name", "country"]),
            ("dim_carrier", "carrier_key", ["carrier_name"]),
            ("dim_warehouse", "warehouse_key", ["warehouse_code", "city"]),
            ("dim_route", "route_key", ["route_name", "lane"]),
            ("dim_product", "product_key", ["category", "abc_class"])]
    for name, key, cols in dims:
        d = d.merge(star[name][[key, *cols]], on=key, how="left")
    dd = star["dim_date"][["date_key", "year_month", "year", "quarter"]]
    return d.merge(dd, left_on="promised_date_key", right_on="date_key", how="left")


def otif_by(star: dict[str, pd.DataFrame], by: str | list[str]) -> pd.DataFrame:
    """OTIF breakdown with each group's share of all OTIF failures (bottleneck score)."""
    d = _with_dims(star)
    total_fail = (d["is_otif"] == 0).sum()
    g = d.groupby(by)
    out = pd.DataFrame({
        "lines": g.size(),
        "otif_rate": g["is_otif"].mean(),
        "on_time_rate": g["is_on_time"].mean(),
        "in_full_rate": g["is_in_full"].mean(),
        "avg_lead_time": g["lead_time_days"].mean(),
        "avg_delay_when_late": d[d["is_on_time"] == 0].groupby(by)["delay_days"].mean(),
        "otif_failures": g["is_otif"].apply(lambda x: int((x == 0).sum())),
    })
    out["share_of_failures"] = out["otif_failures"] / total_fail
    # Failures above what the group would have at the company-wide rate.
    out["excess_failures"] = out["otif_failures"] - out["lines"] * (1 - d["is_otif"].mean())
    return out.astype(float).round(4).reset_index()


def failure_reasons(star: dict[str, pd.DataFrame]) -> pd.DataFrame:
    s = star["fact_shipments"]
    d = s[s["status"] == "DELIVERED"]
    reason = pd.Series("OTIF", index=d.index)
    reason[(d["is_on_time"] == 0) & (d["is_in_full"] == 1)] = "Late only"
    reason[(d["is_on_time"] == 1) & (d["is_in_full"] == 0)] = "Short only"
    reason[(d["is_on_time"] == 0) & (d["is_in_full"] == 0)] = "Late and short"
    out = reason.value_counts().rename_axis("reason").reset_index(name="lines")
    out["share"] = (out["lines"] / out["lines"].sum()).round(4)
    return out


def inventory_by(star: dict[str, pd.DataFrame], by: str) -> pd.DataFrame:
    inv = star["fact_inventory_weekly"]
    if by in star["dim_product"].columns:
        inv = inv.merge(star["dim_product"][["product_key", by]], on="product_key")
    else:
        inv = inv.merge(star["dim_warehouse"][["warehouse_key", by]], on="warehouse_key")
    weeks = inv["snapshot_date_key"].nunique()
    g = inv.groupby(by)
    avg_val = inv.groupby([by, "snapshot_date_key"])["inventory_value_usd"].sum().groupby(by).mean()
    out = pd.DataFrame({
        "cogs_usd": g["cogs_usd"].sum(),
        "avg_inventory_value_usd": avg_val,
        "stockout_rate": g["is_stockout"].mean(),
        "lost_sales_units": g["lost_sales_units"].sum(),
    })
    out["inventory_turnover"] = out["cogs_usd"] * 52 / weeks / out["avg_inventory_value_usd"]
    out["days_of_inventory"] = 365 / out["inventory_turnover"]
    return out.round(4).reset_index()


def monthly_trend(star: dict[str, pd.DataFrame]) -> pd.DataFrame:
    t = otif_by(star, "year_month")
    return t[["year_month", "lines", "otif_rate", "on_time_rate", "in_full_rate", "avg_lead_time"]]


def congestion_check(star: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """On-time rate of ocean freight into each DC by month (exposes the LAX port congestion)."""
    d = _with_dims(star)
    d = d[d["transport_mode"] == "Ocean"]
    return (d.pivot_table(index="year_month", columns="warehouse_code", values="is_on_time",
                          aggfunc="mean").round(3).reset_index())
