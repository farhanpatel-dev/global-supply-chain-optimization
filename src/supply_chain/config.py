"""Project-wide settings: paths, simulation horizon, business rules."""

from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
WAREHOUSE_DB = DATA_DIR / "supply_chain.db"
REPORTS_DIR = ROOT / "reports"
FIGURES_DIR = ROOT / "docs" / "figures"

SEED = 42

# Simulation horizon: two full years of purchase orders.
START_DATE = date(2024, 1, 1)
END_DATE = date(2025, 12, 31)
# The extract was "pulled" on this day: anything not delivered yet is an open order.
DATA_CUTOFF = date(2025, 12, 31)

# Business rules used by the ETL and the KPIs.
ON_TIME_TOLERANCE_DAYS = 0      # delivered on or before the promised date
IN_FULL_TOLERANCE = 1.0         # delivered qty must be >= 100% of ordered qty
MAX_PLAUSIBLE_LEAD_TIME = 180   # days; anything longer is a data-entry error
OPEN_ORDER_GRACE_DAYS = 30      # missing delivery date older than this = data error
OTIF_TARGET = 0.95

# Outlier detection on lead time (per transport mode).
IQR_MULTIPLIER = 1.5
MAD_Z_THRESHOLD = 3.5

# Service level targets by ABC class, used for safety stock.
SERVICE_LEVELS = {"A": 0.98, "B": 0.95, "C": 0.90}
