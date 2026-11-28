"""Build the star schema that Power BI (and the SQLite warehouse) consume.

Facts
  fact_shipments          grain: one purchase-order line
  fact_inventory_weekly   grain: one SKU x DC x week (periodic snapshot)
  fact_inventory_policy   grain: one SKU x DC (safety stock / reorder point, see inventory.py)

Dimensions
  dim_date (role-playing: order / promised / delivery / snapshot date)
  dim_product, dim_supplier, dim_warehouse, dim_carrier, dim_route

Surrogate integer keys are used everywhere so Power BI relationships are
single-column, integer, one-to-many.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .generate_data import haversine_km


def _date_key(s: pd.Series) -> pd.Series:
    """2024-03-05 -> 20240305 (nullable int)."""
    return pd.to_numeric(s.dt.strftime("%Y%m%d"), errors="coerce").astype("Int64")


def build_dim_date(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    dates = pd.date_range(start.to_period("Y").start_time, end.to_period("Y").end_time.normalize())
    return pd.DataFrame({
        "date_key": _date_key(pd.Series(dates)).astype(int),
        "date": dates.strftime("%Y-%m-%d"),
        "year": dates.year,
        "quarter": "Q" + dates.quarter.astype(str),
        "month_num": dates.month,
        "month_name": dates.strftime("%b"),
        "year_month": dates.strftime("%Y-%m"),
        "week_start": (dates - pd.to_timedelta(dates.day_of_week, unit="D")).strftime("%Y-%m-%d"),
        "iso_week": dates.isocalendar().week.to_numpy(),
        "day_of_week": dates.strftime("%a"),
        "is_weekend": (dates.day_of_week >= 5).astype(int),
    })


def abc_classify(value: pd.Series, a: float = 0.80, b: float = 0.95) -> pd.Series:
    """Pareto ABC: top items making up 80% of value = A, next 15% = B, rest = C."""
    order = value.sort_values(ascending=False)
    cum = order.cumsum() / order.sum()
    # An item is A if the cumulative share *before* it is still under 80%.
    prev = cum.shift(fill_value=0)
    cls = np.where(prev < a, "A", np.where(prev < b, "B", "C"))
    return pd.Series(cls, index=order.index).reindex(value.index)


def build_dimensions(clean: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    s, inv = clean["shipments"], clean["inventory"]
    products = clean["products"].copy()

    # ABC class by consumption value (units shipped x unit cost) over the horizon.
    cost = products.set_index("sku")["unit_cost_usd"]
    value = (inv.groupby("sku")["units_shipped"].sum() * cost).reindex(products["sku"]).fillna(0)
    products["annual_consumption_usd"] = (value.to_numpy() / 2).round(2)
    products["abc_class"] = abc_classify(pd.Series(value.to_numpy(), index=products.index))
    products.insert(0, "product_key", np.arange(1, len(products) + 1))

    suppliers = clean["suppliers"].copy()
    suppliers.insert(0, "supplier_key", np.arange(1, len(suppliers) + 1))
    suppliers = suppliers[["supplier_key", "supplier_id", "supplier_name", "country", "region",
                           "origin_port", "latitude", "longitude", "processing_days_mean"]]

    warehouses = clean["warehouses"].copy()
    warehouses.insert(0, "warehouse_key", np.arange(1, len(warehouses) + 1))

    carriers = clean["carriers"][["carrier_id", "carrier_name", "mode"]].copy()
    carriers = pd.concat([pd.DataFrame([{"carrier_id": "CR-00", "carrier_name": "Unknown",
                                         "mode": "Unknown"}]), carriers], ignore_index=True)
    carriers.insert(0, "carrier_key", np.arange(0, len(carriers)))

    # Route = origin port -> DC by mode. Coordinates feed the map visuals.
    r = s[["origin_port", "warehouse_code", "transport_mode"]].drop_duplicates()
    ports = suppliers.drop_duplicates("origin_port").set_index("origin_port")
    wh = warehouses.set_index("warehouse_code")
    r = r.assign(
        origin_country=ports.loc[r["origin_port"], "country"].to_numpy(),
        origin_region=ports.loc[r["origin_port"], "region"].to_numpy(),
        origin_lat=ports.loc[r["origin_port"], "latitude"].to_numpy(),
        origin_lon=ports.loc[r["origin_port"], "longitude"].to_numpy(),
        dest_city=wh.loc[r["warehouse_code"], "city"].to_numpy(),
        dest_region=wh.loc[r["warehouse_code"], "region"].to_numpy(),
        dest_lat=wh.loc[r["warehouse_code"], "latitude"].to_numpy(),
        dest_lon=wh.loc[r["warehouse_code"], "longitude"].to_numpy(),
    ).sort_values(["origin_port", "warehouse_code", "transport_mode"]).reset_index(drop=True)
    r["distance_km"] = haversine_km(r["origin_lat"], r["origin_lon"], r["dest_lat"], r["dest_lon"]).round(0)
    r["route_name"] = r["origin_port"] + " → " + r["dest_city"] + " (" + r["transport_mode"] + ")"
    r["lane"] = r["origin_region"] + " → " + r["dest_region"]
    r.insert(0, "route_key", np.arange(1, len(r) + 1))

    all_dates = pd.concat([s["order_date"], s["promised_date"], s["delivery_date"],
                           inv["week_start_date"]]).dropna()
    dim_date = build_dim_date(all_dates.min(), all_dates.max())

    return {"dim_date": dim_date, "dim_product": products, "dim_supplier": suppliers,
            "dim_warehouse": warehouses, "dim_carrier": carriers, "dim_route": r}


def build_fact_shipments(s: pd.DataFrame, dims: dict[str, pd.DataFrame]) -> pd.DataFrame:
    key = lambda dim, col, k: dims[dim].set_index(col)[k]  # noqa: E731
    route = dims["dim_route"].set_index(["origin_port", "warehouse_code", "transport_mode"])["route_key"]
    f = pd.DataFrame({
        "shipment_id": s["shipment_id"],
        "po_number": s["po_number"],
        "order_date_key": _date_key(s["order_date"]),
        "promised_date_key": _date_key(s["promised_date"]),
        "ship_date_key": _date_key(s["ship_date"]),
        "delivery_date_key": _date_key(s["delivery_date"]),
        "product_key": s["sku"].map(key("dim_product", "sku", "product_key")),
        "supplier_key": s["supplier_id"].map(key("dim_supplier", "supplier_id", "supplier_key")),
        "warehouse_key": s["warehouse_code"].map(key("dim_warehouse", "warehouse_code", "warehouse_key")),
        "carrier_key": s["carrier_name"].map(key("dim_carrier", "carrier_name", "carrier_key")),
        "route_key": route.reindex(pd.MultiIndex.from_frame(
            s[["origin_port", "warehouse_code", "transport_mode"]])).to_numpy(),
        "transport_mode": s["transport_mode"],
        "status": s["status"],
        "qty_ordered": s["qty_ordered"].astype(int),
        "qty_delivered": s["qty_delivered"].astype("Int64"),
        "freight_cost_usd": s["freight_cost_usd"],
        "freight_imputed": s["freight_imputed"],
        "lead_time_days": s["lead_time_days"].astype("Int64"),
        "transit_days": s["transit_days"].astype("Int64"),
        "delay_days": s["delay_days"].astype("Int64"),
        "is_on_time": s["is_on_time"].astype("Int64"),
        "is_in_full": s["is_in_full"].astype("Int64"),
        "is_otif": s["is_otif"].astype("Int64"),
        "fill_rate": s["fill_rate"].round(4),
        "is_lead_time_outlier": s["is_lead_time_outlier"].astype(int),
    })
    cost = dims["dim_product"].set_index("product_key")["unit_cost_usd"]
    f["order_value_usd"] = (f["qty_ordered"] * f["product_key"].map(cost)).round(2)
    if f[["product_key", "supplier_key", "warehouse_key", "carrier_key", "route_key"]].isna().any().any():
        raise ValueError("fact_shipments has unmatched dimension keys")
    return f


def build_fact_inventory(inv: pd.DataFrame, dims: dict[str, pd.DataFrame]) -> pd.DataFrame:
    prod = dims["dim_product"].set_index("sku")
    f = pd.DataFrame({
        "snapshot_date_key": _date_key(inv["week_start_date"]).astype(int),
        "product_key": inv["sku"].map(prod["product_key"]),
        "warehouse_key": inv["warehouse_code"].map(
            dims["dim_warehouse"].set_index("warehouse_code")["warehouse_key"]),
        "opening_on_hand": inv["opening_on_hand"],
        "units_received": inv["units_received"],
        "units_demanded": inv["units_demanded"],
        "units_shipped": inv["units_shipped"],
        "closing_on_hand": inv["closing_on_hand"],
    })
    unit_cost = inv["sku"].map(prod["unit_cost_usd"])
    f["inventory_value_usd"] = (f["closing_on_hand"] * unit_cost).round(2)
    f["cogs_usd"] = (f["units_shipped"] * unit_cost).round(2)
    f["lost_sales_units"] = f["units_demanded"] - f["units_shipped"]
    f["is_stockout"] = (f["lost_sales_units"] > 0).astype(int)
    return f
