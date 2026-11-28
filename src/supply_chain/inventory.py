"""Safety stock and reorder point per SKU x DC.

Formula (demand AND lead time both vary):

    SS  = Z * sqrt( LT_avg * sigma_d^2  +  d_avg^2 * sigma_LT^2 )
    ROP = d_avg * LT_avg + SS

  d_avg, sigma_d   daily demand mean / standard deviation
                   (from weekly WMS demand: sigma_daily = sigma_weekly / sqrt(7),
                   which assumes days within a week are independent)
  LT_avg, sigma_LT lead time in days from delivered PO lines, *excluding* flagged
                   outliers so one-off disruptions don't inflate the buffer
  Z                service-level factor, set by ABC class (A 98%, B 95%, C 90%)

Target average inventory = SS + Q/2, where Q is the cycle stock ordered every
review period (d_avg x 11 days). Comparing that with the actual average on-hand
over the last 13 weeks shows where stock is too high (cash tied up) or too low
(stockout risk).
"""

from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pandas as pd

from . import config
from .generate_data import REVIEW_PERIOD_DAYS


def z_for(service_level: float) -> float:
    return NormalDist().inv_cdf(service_level)


def safety_stock(z, d_avg, sigma_d, lt_avg, sigma_lt):
    return z * np.sqrt(lt_avg * sigma_d ** 2 + d_avg ** 2 * sigma_lt ** 2)


def lead_time_stats(f: pd.DataFrame, exclude_outliers: bool = True) -> pd.DataFrame:
    d = f[f["status"] == "DELIVERED"]
    if exclude_outliers:
        d = d[d["is_lead_time_outlier"] == 0]
    g = d.groupby(["product_key", "warehouse_key"])["lead_time_days"]
    return pd.DataFrame({"lt_avg": g.mean().astype(float), "lt_std": g.std().astype(float),
                         "lt_obs": g.size()})


def build_policy(fact_shipments: pd.DataFrame, fact_inventory: pd.DataFrame,
                 dim_product: pd.DataFrame, recent_weeks: int = 13) -> pd.DataFrame:
    inv = fact_inventory
    dem = inv.groupby(["product_key", "warehouse_key"])["units_demanded"]
    demand = pd.DataFrame({"d_avg": dem.mean() / 7, "sigma_d": dem.std() / np.sqrt(7)})

    last = sorted(inv["snapshot_date_key"].unique())[-recent_weeks:]
    recent = inv[inv["snapshot_date_key"].isin(last)].groupby(["product_key", "warehouse_key"])
    current = pd.DataFrame({"current_avg_on_hand": recent["closing_on_hand"].mean(),
                            "recent_stockout_weeks": recent["is_stockout"].sum()})

    lt = lead_time_stats(fact_shipments, exclude_outliers=True)
    lt_all = lead_time_stats(fact_shipments, exclude_outliers=False).add_suffix("_incl_outliers")

    p = demand.join(lt, how="inner").join(lt_all).join(current).reset_index()
    prod = dim_product.set_index("product_key")
    p["abc_class"] = p["product_key"].map(prod["abc_class"])
    p["unit_cost_usd"] = p["product_key"].map(prod["unit_cost_usd"])
    p["service_level"] = p["abc_class"].map(config.SERVICE_LEVELS)
    p["z"] = p["service_level"].map(z_for)

    p["safety_stock"] = np.ceil(safety_stock(p["z"], p["d_avg"], p["sigma_d"], p["lt_avg"], p["lt_std"]))
    p["safety_stock_incl_outliers"] = np.ceil(safety_stock(
        p["z"], p["d_avg"], p["sigma_d"], p["lt_avg_incl_outliers"], p["lt_std_incl_outliers"]))
    p["reorder_point"] = np.ceil(p["d_avg"] * p["lt_avg"] + p["safety_stock"])
    p["cycle_stock"] = np.ceil(p["d_avg"] * REVIEW_PERIOD_DAYS / 2)
    p["target_avg_inventory"] = p["safety_stock"] + p["cycle_stock"]
    p["excess_units"] = p["current_avg_on_hand"] - p["target_avg_inventory"]
    p["excess_value_usd"] = (p["excess_units"] * p["unit_cost_usd"]).round(2)
    p["stock_status"] = np.select(
        [p["current_avg_on_hand"] < p["safety_stock"],
         p["current_avg_on_hand"] > p["target_avg_inventory"] * 1.5],
        ["Understocked", "Overstocked"], "Healthy")

    cols = ["product_key", "warehouse_key", "abc_class", "service_level", "z", "d_avg", "sigma_d",
            "lt_avg", "lt_std", "lt_obs", "lt_std_incl_outliers", "safety_stock",
            "safety_stock_incl_outliers", "reorder_point", "cycle_stock", "target_avg_inventory",
            "current_avg_on_hand", "recent_stockout_weeks", "unit_cost_usd", "excess_units",
            "excess_value_usd", "stock_status"]
    out = p[cols].copy()
    for c in ["z", "d_avg", "sigma_d", "lt_avg", "lt_std", "lt_std_incl_outliers", "current_avg_on_hand",
              "excess_units"]:
        out[c] = out[c].round(3)
    return out
