"""Export every Streamlit dashboard chart as a PNG (and the route map as interactive HTML).

    python scripts/export_dashboard_plots.py

Writes to docs/figures/dashboard/. Uses the same chart functions as the app,
so the images match what the dashboard shows with no filters applied.
Needs `kaleido` (pip install -e ".[app]").
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "dashboard"))

import charts  # noqa: E402

from supply_chain import config  # noqa: E402

OUT = ROOT / "docs" / "figures" / "dashboard"
TABLES = ["dim_date", "dim_product", "dim_supplier", "dim_warehouse", "dim_carrier", "dim_route",
          "fact_shipments", "fact_inventory_weekly", "fact_inventory_policy"]


def load() -> dict[str, pd.DataFrame]:
    if not (config.PROCESSED_DIR / "fact_shipments.csv").exists():
        from supply_chain import pipeline
        pipeline.main(["--no-figures"])
    return {t: pd.read_csv(config.PROCESSED_DIR / f"{t}.csv") for t in TABLES}


def main() -> None:
    star = load()
    dd = star["dim_date"][["date_key", "year_month", "year"]]
    prod = star["dim_product"][["product_key", "category", "abc_class"]]
    wh = star["dim_warehouse"][["warehouse_key", "warehouse_code", "city"]]
    ship = (star["fact_shipments"]
            .merge(dd, left_on="promised_date_key", right_on="date_key")
            .merge(star["dim_supplier"][["supplier_key", "supplier_id", "supplier_name", "country"]],
                   on="supplier_key")
            .merge(wh, on="warehouse_key")
            .merge(star["dim_carrier"][["carrier_key", "carrier_name"]], on="carrier_key")
            .merge(prod, on="product_key"))
    d = ship[ship["status"] == "DELIVERED"]
    inv = star["fact_inventory_weekly"].merge(prod, on="product_key")
    pol = star["fact_inventory_policy"]

    figures = {
        "01_otif_trend": (charts.otif_trend(d), 1200),
        "02_failure_reasons": (charts.failure_reasons_bar(d), 800),
        "03_lead_time_by_mode": (charts.lead_time_by_mode(d), 1000),
        "04_supplier_bottlenecks": (charts.supplier_bar(d), 1000),
        "05_carrier_in_full": (charts.carrier_in_full(d), 900),
        "06_dc_month_heatmap": (charts.dc_month_heatmap(d), 1200),
        "07_route_map_on_time": (charts.route_map(d, star["dim_route"], star["dim_warehouse"],
                                                  star["dim_supplier"], "On-time rate"), 1400),
        "08_route_map_mode": (charts.route_map(d, star["dim_route"], star["dim_warehouse"],
                                               star["dim_supplier"], "Transport mode"), 1400),
        "09_turnover_by_category": (charts.turnover_by_category(inv), 900),
        "10_stockout_by_abc": (charts.stockout_by_abc(inv), 800),
        "11_stock_status": (charts.stock_status(pol), 900),
        "12_safety_stock_curve": (charts.safety_stock_curve(pol), 1000),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (fig, width) in figures.items():
        fig.write_image(OUT / f"{name}.png", width=width, height=fig.layout.height, scale=2)
        print(f"wrote {name}.png")
    figures["07_route_map_on_time"][0].write_html(OUT / "route_map.html", include_plotlyjs="cdn")
    print("wrote route_map.html")


if __name__ == "__main__":
    main()
