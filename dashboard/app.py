"""Interactive companion to the Power BI report.

    streamlit run dashboard/app.py

Reads the star schema from data/processed/. If it is missing (fresh clone or a
cloud deploy), it runs the pipeline first (~15 s).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "dashboard"))

import charts  # noqa: E402

from supply_chain import config  # noqa: E402

TABLES = ["dim_date", "dim_product", "dim_supplier", "dim_warehouse", "dim_carrier", "dim_route",
          "fact_shipments", "fact_inventory_weekly", "fact_inventory_policy"]

st.set_page_config(page_title="Global Supply Chain Optimization", page_icon="🚢", layout="wide")


@st.cache_data(show_spinner="Building the star schema (first run only)...")
def load() -> dict[str, pd.DataFrame]:
    if not (config.PROCESSED_DIR / "fact_shipments.csv").exists():
        from supply_chain import pipeline
        pipeline.main(["--no-figures"])
    return {t: pd.read_csv(config.PROCESSED_DIR / f"{t}.csv") for t in TABLES}


@st.cache_data
def enrich(star: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Join facts to the dimension attributes the charts need."""
    dd = star["dim_date"][["date_key", "year_month", "year"]]
    prod = star["dim_product"][["product_key", "sku", "product_name", "category", "abc_class"]]
    wh = star["dim_warehouse"][["warehouse_key", "warehouse_code", "city"]]
    ship = (star["fact_shipments"]
            .merge(dd, left_on="promised_date_key", right_on="date_key")
            .merge(star["dim_supplier"][["supplier_key", "supplier_id", "supplier_name", "country"]],
                   on="supplier_key")
            .merge(wh, on="warehouse_key")
            .merge(star["dim_carrier"][["carrier_key", "carrier_name"]], on="carrier_key")
            .merge(prod, on="product_key"))
    inv = star["fact_inventory_weekly"].merge(prod, on="product_key").merge(wh, on="warehouse_key")
    inv["year"] = inv["snapshot_date_key"] // 10000
    pol = star["fact_inventory_policy"].merge(prod.drop(columns="abc_class"), on="product_key").merge(
        wh, on="warehouse_key")
    return ship, inv, pol


star = load()
ship, inv_all, pol_all = enrich(star)

# ------------------------------------------------------------------ filters
st.title("Global Supply Chain Optimization")
st.caption("Inbound purchase-order lines from 36 suppliers in 14 countries to 8 distribution centres, 2024-2025. "
           "OTIF is bucketed by promised date.")

c1, c2, c3, c4 = st.columns(4)
all_years = sorted(ship["year"].unique())
years = c1.multiselect("Year (promised)", all_years, default=all_years)
dcs = c2.multiselect("Distribution centre", sorted(ship["warehouse_code"].unique()))
modes = c3.multiselect("Transport mode", sorted(ship["transport_mode"].unique()))
cats = c4.multiselect("Category", sorted(ship["category"].unique()))

f = ship[ship["year"].isin(years)]
inv = inv_all[inv_all["year"].isin(years)]
pol = pol_all
if dcs:
    f = f[f["warehouse_code"].isin(dcs)]
    inv = inv[inv["warehouse_code"].isin(dcs)]
    pol = pol[pol["warehouse_code"].isin(dcs)]
if modes:
    f = f[f["transport_mode"].isin(modes)]
if cats:
    f, inv, pol = f[f["category"].isin(cats)], inv[inv["category"].isin(cats)], pol[pol["category"].isin(cats)]
d = f[f["status"] == "DELIVERED"]
if d.empty or inv.empty:
    st.warning("No data matches these filters.")
    st.stop()

weeks = inv["snapshot_date_key"].nunique()
avg_inv = inv.groupby("snapshot_date_key")["inventory_value_usd"].sum().mean()
turnover = inv["cogs_usd"].sum() * 52 / weeks / avg_inv

# ------------------------------------------------------------------ KPI tiles
k = st.columns(6)
k[0].metric("OTIF", f"{d['is_otif'].mean():.1%}", f"{d['is_otif'].mean() - config.OTIF_TARGET:+.1%} vs 95% target")
k[1].metric("On time", f"{d['is_on_time'].mean():.1%}")
k[2].metric("In full", f"{d['is_in_full'].mean():.1%}")
k[3].metric("Avg lead time", f"{d['lead_time_days'].mean():.1f} days")
k[4].metric("Inventory turnover", f"{turnover:.1f}x", f"{365 / turnover:.0f} days of stock", delta_color="off")
k[5].metric("Stockout rate", f"{inv['is_stockout'].mean():.1%}", "SKU-DC-weeks", delta_color="off")

tab_overview, tab_bottle, tab_map, tab_inv, tab_data = st.tabs(
    ["Overview", "Bottlenecks", "Shipping routes", "Inventory & safety stock", "Data"])

fmt = {"otif": "{:.1%}", "on_time": "{:.1%}", "in_full": "{:.1%}", "avg_lead": "{:.1f}",
       "share_of_failures": "{:.1%}", "lines": "{:,}", "failures": "{:,}"}

with tab_overview:
    st.plotly_chart(charts.otif_trend(d), width="stretch")
    a, b = st.columns(2)
    a.plotly_chart(charts.failure_reasons_bar(d), width="stretch")
    b.plotly_chart(charts.lead_time_by_mode(d), width="stretch")

with tab_bottle:
    a, b = st.columns([3, 2])
    a.plotly_chart(charts.supplier_bar(d), width="stretch")
    b.plotly_chart(charts.carrier_in_full(d), width="stretch")
    heat_mode = st.radio("Heatmap mode", ["Ocean", "All modes"], horizontal=True)
    st.plotly_chart(charts.dc_month_heatmap(d, None if heat_mode == "All modes" else heat_mode), width="stretch")
    st.subheader("Supplier scorecard")
    st.dataframe(charts.scorecard(d, ["supplier_id", "supplier_name", "country"]).style.format(fmt),
                 width="stretch", hide_index=True)

with tab_map:
    color_by = st.radio("Colour routes by", ["On-time rate", "Transport mode"], horizontal=True)
    st.plotly_chart(charts.route_map(d, star["dim_route"], star["dim_warehouse"], star["dim_supplier"], color_by),
                    width="stretch")
    rv = (d.groupby("route_key").agg(lines=("shipment_id", "size"), on_time=("is_on_time", "mean"),
                                     lead=("lead_time_days", "mean")).reset_index().merge(star["dim_route"]))
    st.dataframe(rv.sort_values("on_time")[["route_name", "lane", "distance_km", "lines", "on_time", "lead"]]
                 .style.format({"on_time": "{:.1%}", "lead": "{:.1f}", "lines": "{:,}", "distance_km": "{:,.0f}"}),
                 width="stretch", hide_index=True)

with tab_inv:
    a, b = st.columns(2)
    a.plotly_chart(charts.turnover_by_category(inv), width="stretch")
    b.plotly_chart(charts.stockout_by_abc(inv), width="stretch")
    a, b = st.columns(2)
    a.plotly_chart(charts.stock_status(pol), width="stretch")
    b.plotly_chart(charts.safety_stock_curve(pol), width="stretch")

    excess = pol["excess_value_usd"].clip(lower=0).sum()
    under = (pol["stock_status"] == "Understocked").sum()
    st.info(f"**{under}** SKU-DC pairs sit below safety stock while overstocked pairs hold "
            f"**${excess / 1e6:,.1f}M** above target. Rebalancing frees cash and cuts stockout risk at the same time.")
    st.markdown("**Safety stock = Z × √(LT × σd² + d² × σLT²)**, reorder point = d × LT + SS. "
                "Z from the ABC service level (A 98%, B 95%, C 90%).")
    show = pol[["sku", "product_name", "warehouse_code", "abc_class", "d_avg", "sigma_d", "lt_avg", "lt_std",
                "safety_stock", "reorder_point", "current_avg_on_hand", "target_avg_inventory", "excess_value_usd",
                "stock_status"]].sort_values("excess_value_usd", ascending=False)
    st.dataframe(show.style.format({"d_avg": "{:.1f}", "sigma_d": "{:.1f}", "lt_avg": "{:.1f}", "lt_std": "{:.1f}",
                                    "safety_stock": "{:,.0f}", "reorder_point": "{:,.0f}",
                                    "current_avg_on_hand": "{:,.0f}", "target_avg_inventory": "{:,.0f}",
                                    "excess_value_usd": "${:,.0f}"}),
                 width="stretch", hide_index=True)

with tab_data:
    st.markdown("Star schema tables (same CSVs the Power BI model imports).")
    t = st.selectbox("Table", TABLES, index=6)
    st.dataframe(star[t].head(500), width="stretch", hide_index=True)
    st.download_button(f"Download {t}.csv", star[t].to_csv(index=False), file_name=f"{t}.csv")
