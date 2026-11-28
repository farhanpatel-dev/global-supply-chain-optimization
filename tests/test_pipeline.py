"""Integration tests: data size, schema integrity, planted effects, SQL/pandas agreement."""

import sqlite3

import pandas as pd
import pytest

from supply_chain import kpis, warehouse


def test_dataset_is_resume_sized(built):
    assert built["truth"]["raw_shipment_rows"] > 50_000
    assert len(built["star"]["fact_shipments"]) > 50_000


def test_etl_removes_all_injected_errors(built):
    s = built["clean"]["shipments"]
    assert s["shipment_id"].is_unique
    assert (s["qty_ordered"] > 0).all()
    assert s["transport_mode"].isin(["Ocean", "Air", "Road", "Rail"]).all()
    d = s[s["status"] == "DELIVERED"]
    assert d["lead_time_days"].between(0, 180).all()
    assert s["freight_cost_usd"].notna().all()


def test_fact_keys_resolve(built):
    star = built["star"]
    f = star["fact_shipments"]
    assert f["product_key"].isin(star["dim_product"]["product_key"]).all()
    assert f["route_key"].isin(star["dim_route"]["route_key"]).all()
    assert f["order_date_key"].isin(star["dim_date"]["date_key"]).all()
    with sqlite3.connect(built["db"]) as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_planted_supplier_delays_are_the_worst(built):
    sc = kpis.otif_by(built["star"], "supplier_id").sort_values("otif_rate")
    planted = set(built["truth"]["planted"]["P1_delayed_suppliers"])
    assert set(sc["supplier_id"].head(len(planted))) == planted


def test_planted_carrier_has_lowest_in_full(built):
    sc = kpis.otif_by(built["star"], "carrier_name")
    sc = sc[sc["carrier_name"] != "Unknown"].sort_values("in_full_rate")
    assert sc["carrier_name"].iloc[0] == built["truth"]["planted"]["P3_short_shipping_carrier"]


def test_lax_congestion_visible(built):
    c = kpis.congestion_check(built["star"]).set_index("year_month")
    assert c.loc["2024-09", "DC-LAX"] < c.loc["2024-09"].drop("DC-LAX").mean() - 0.3


def _db(built, name):
    with sqlite3.connect(built["db"]) as con:
        return pd.read_sql_query(warehouse.named_queries()[name], con)


def test_sql_matches_pandas_otif(built):
    head = kpis.headline(built["star"])
    row = _db(built, "otif_overall").iloc[0]
    assert row["delivered_lines"] == head["po_lines_delivered"]
    assert row["otif_rate"] == pytest.approx(head["otif_rate"], abs=1e-6)
    assert row["in_full_rate"] == pytest.approx(head["in_full_rate"], abs=1e-6)


def test_sql_matches_pandas_turnover(built):
    head = kpis.headline(built["star"])
    row = _db(built, "inventory_turnover").iloc[0]
    assert row["inventory_turnover"] == pytest.approx(head["inventory_turnover"], abs=1e-3)


def test_every_named_query_runs(built):
    for name in warehouse.named_queries():
        assert len(_db(built, name)) > 0, name


def test_safety_stock_policy_is_complete(built):
    p = built["star"]["fact_inventory_policy"]
    assert len(p) == built["truth"]["sku_dc_lanes"]
    assert (p["safety_stock"] >= 0).all()
    assert (p["reorder_point"] > p["safety_stock"]).all()
    # Excluding outliers should never increase lead-time sigma on aggregate.
    assert p["safety_stock"].sum() <= p["safety_stock_incl_outliers"].sum()
