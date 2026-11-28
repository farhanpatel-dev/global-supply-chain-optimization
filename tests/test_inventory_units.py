import math

import pandas as pd
import pytest

from supply_chain import inventory, schema


def test_safety_stock_formula():
    # Z=1.645 (95%), d=100/day, sd_d=20, LT=10 days, sd_LT=2 days
    ss = inventory.safety_stock(1.645, 100, 20, 10, 2)
    assert ss == pytest.approx(1.645 * math.sqrt(10 * 400 + 10000 * 4))


def test_no_lead_time_variance_reduces_to_demand_only():
    assert inventory.safety_stock(2, 50, 10, 9, 0) == pytest.approx(2 * 10 * 3)


def test_z_scores():
    assert inventory.z_for(0.95) == pytest.approx(1.6449, abs=1e-4)
    assert inventory.z_for(0.98) == pytest.approx(2.0537, abs=1e-4)


def test_abc_classify():
    value = pd.Series([700, 150, 100, 30, 20])
    assert schema.abc_classify(value).tolist() == ["A", "A", "B", "C", "C"]
