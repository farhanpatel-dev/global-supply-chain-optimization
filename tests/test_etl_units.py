import numpy as np
import pandas as pd

from supply_chain import etl


def test_parse_mixed_dates_handles_both_formats():
    s = pd.Series(["2024-03-05", "05-Mar-2024", "", " 2025-12-31 "])
    out = etl.parse_mixed_dates(s)
    assert out.iloc[0] == out.iloc[1] == pd.Timestamp("2024-03-05")
    assert pd.isna(out.iloc[2])
    assert out.iloc[3] == pd.Timestamp("2025-12-31")


def test_parse_money():
    out = etl.parse_money(pd.Series(["$1,234.50", "99.10", ""]))
    assert out.iloc[0] == 1234.50 and out.iloc[1] == 99.10 and np.isnan(out.iloc[2])


def test_mode_and_country_synonyms():
    modes = etl.normalize_mode(pd.Series(["Sea", "TRUCK", "Air Freight", "train", "ocean "]))
    assert modes.tolist() == ["Ocean", "Road", "Air", "Rail", "Ocean"]
    countries = etl.normalize_country(pd.Series(["Viet Nam", "USA", "Japan"]))
    assert countries.tolist() == ["Vietnam", "United States", "Japan"]


def test_outlier_flag_needs_both_tests():
    rng = np.random.default_rng(0)
    lt = np.r_[rng.normal(30, 2, 200).round(), [90, 95]]
    df = pd.DataFrame({
        "status": "DELIVERED", "origin_port": "X", "warehouse_code": "DC-A",
        "transport_mode": "Ocean", "lead_time_days": lt,
    })
    out = etl.flag_lead_time_outliers(df)
    assert out["is_lead_time_outlier"].iloc[-2:].tolist() == [1, 1]
    assert out["is_lead_time_outlier"].iloc[:-2].sum() <= 2


def test_derive_metrics_flags():
    df = pd.DataFrame({
        "order_date": pd.to_datetime(["2024-01-01"] * 3),
        "promised_date": pd.to_datetime(["2024-01-20"] * 3),
        "ship_date": pd.to_datetime(["2024-01-05"] * 3),
        "delivery_date": pd.to_datetime(["2024-01-20", "2024-01-25", None]),
        "qty_ordered": [100, 100, 100],
        "qty_delivered": [90, 100, np.nan],
    })
    out = etl.derive_metrics(df)
    assert out["is_on_time"].tolist()[:2] == [1, 0]
    assert out["is_in_full"].tolist()[:2] == [0, 1]
    assert out["is_otif"].tolist()[:2] == [0, 0]
    assert out["status"].tolist() == ["DELIVERED", "DELIVERED", "OPEN"]
    assert np.isnan(out["is_otif"].iloc[2])
