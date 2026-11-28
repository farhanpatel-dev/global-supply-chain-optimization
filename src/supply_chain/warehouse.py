"""Load the star schema into SQLite and run the named KPI queries."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pandas as pd

from . import config

SQL_DIR = config.ROOT / "sql"
LOAD_ORDER = ["dim_date", "dim_product", "dim_supplier", "dim_warehouse", "dim_carrier",
              "dim_route", "fact_shipments", "fact_inventory_weekly", "fact_inventory_policy"]


def load(star: dict[str, pd.DataFrame], db_path: Path = config.WAREHOUSE_DB) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.executescript((SQL_DIR / "01_schema.sql").read_text(encoding="utf-8"))
        for name in LOAD_ORDER:
            df = star[name].copy()
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({name})")]
            df = df[cols].astype(object).where(df[cols].notna(), None)
            con.executemany(f"INSERT INTO {name} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                            df.itertuples(index=False, name=None))
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise ValueError(f"Foreign key violations: {bad[:5]}")
    return db_path


def named_queries(path: Path = SQL_DIR / "02_kpi_queries.sql") -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^-- name:\s*(\w+)\s*$", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def run_query(name: str, db_path: Path = config.WAREHOUSE_DB) -> pd.DataFrame:
    with sqlite3.connect(db_path) as con:
        return pd.read_sql_query(named_queries()[name], con)
