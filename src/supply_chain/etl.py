"""Pandas ETL: clean the raw purchase-order extract and validate the WMS export.

Pipeline (each step logs how many rows it touched to the data-quality report):

  1. Standardize text   - trim/upper-case keys, map mode synonyms, match carriers to master
  2. Parse types        - mixed date formats, "$1,234.50" money strings, quantities
  3. De-duplicate       - exact duplicates and re-sent EDI messages
  4. Validate           - referential integrity, impossible dates, impossible quantities
  5. Derive             - lead time, transit time, delay, on-time / in-full / OTIF flags
  6. Outliers           - flag lead-time outliers per route (IQR + MAD consensus)
  7. Impute             - missing freight cost from the route median (flagged)

Data errors are removed. Statistical outliers are kept and *flagged*, because a
late shipment is still a late shipment for OTIF, but it should not inflate the
"normal" lead-time variability used for safety stock.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config

MODE_MAP = {
    "ocean": "Ocean", "sea": "Ocean", "sea freight": "Ocean",
    "air": "Air", "air freight": "Air",
    "road": "Road", "truck": "Road",
    "rail": "Rail", "train": "Rail",
}

COUNTRY_MAP = {
    "viet nam": "Vietnam", "usa": "United States", "u.s.": "United States",
    "korea, republic of": "South Korea", "turkiye": "Turkey",
}

REGION = {
    "China": "Asia", "Vietnam": "Asia", "India": "Asia", "Bangladesh": "Asia",
    "South Korea": "Asia", "Japan": "Asia", "Taiwan": "Asia",
    "Mexico": "North America", "United States": "North America",
    "Germany": "Europe", "Poland": "Europe", "Turkey": "Europe", "Italy": "Europe",
    "Brazil": "South America",
}


@dataclass
class QualityLog:
    """Row counts per cleaning rule, rendered into reports/data_quality_report.md."""

    steps: list[dict] = field(default_factory=list)

    def add(self, stage: str, rule: str, rows: int, action: str) -> None:
        self.steps.append(dict(stage=stage, rule=rule, rows=int(rows), action=action))

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.steps)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #

def load_raw(raw_dir=config.RAW_DIR) -> dict[str, pd.DataFrame]:
    return {
        "shipments": pd.read_csv(raw_dir / "shipments_raw.csv", dtype=str, keep_default_na=False),
        "inventory": pd.read_csv(raw_dir / "inventory_weekly.csv", parse_dates=["week_start_date"]),
        "products": pd.read_csv(raw_dir / "products.csv"),
        "suppliers": pd.read_csv(raw_dir / "suppliers.csv"),
        "warehouses": pd.read_csv(raw_dir / "warehouses.csv"),
        "carriers": pd.read_csv(raw_dir / "carriers.csv"),
    }


# --------------------------------------------------------------------------- #
# Parsers
# --------------------------------------------------------------------------- #

def parse_mixed_dates(s: pd.Series) -> pd.Series:
    """Parse a column holding both ISO (2024-03-05) and 05-Mar-2024 dates."""
    s = s.str.strip().replace("", np.nan)
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    alt = pd.to_datetime(s, format="%d-%b-%Y", errors="coerce")
    return iso.fillna(alt)


def parse_money(s: pd.Series) -> pd.Series:
    """'$1,234.50' / '1234.50' / '' -> float (NaN when empty)."""
    cleaned = s.str.replace(r"[$,\s]", "", regex=True).replace("", np.nan)
    return pd.to_numeric(cleaned, errors="coerce")


def normalize_mode(s: pd.Series) -> pd.Series:
    return s.str.strip().str.lower().map(MODE_MAP)


def normalize_country(s: pd.Series) -> pd.Series:
    key = s.str.strip().str.lower()
    return key.map(COUNTRY_MAP).fillna(s.str.strip())


# --------------------------------------------------------------------------- #
# Master data
# --------------------------------------------------------------------------- #

def clean_suppliers(suppliers: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    df = suppliers.copy()
    before = df["country"].copy()
    df["country"] = normalize_country(df["country"])
    log.add("suppliers", "Inconsistent country spelling (Viet Nam, USA, U.S., ...)",
            (before != df["country"]).sum(), "mapped to canonical name")
    df["region"] = df["country"].map(REGION)
    return df


# --------------------------------------------------------------------------- #
# Shipments
# --------------------------------------------------------------------------- #

def standardize(df: pd.DataFrame, carriers: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        df[col] = df[col].str.strip()

    ids_before = df["supplier_id"].copy()
    for col in ["shipment_id", "po_number", "sku", "supplier_id", "warehouse_code"]:
        df[col] = df[col].str.upper()
    log.add("standardize", "Supplier IDs with stray whitespace / lower case",
            (ids_before != df["supplier_id"]).sum(), "trimmed and upper-cased")

    raw_mode = df["transport_mode"]
    df["transport_mode"] = normalize_mode(raw_mode)
    canonical = raw_mode.isin(["Ocean", "Air", "Road", "Rail"])
    log.add("standardize", "Transport mode synonyms (Sea, TRUCK, Air Freight, ...)",
            (~canonical).sum(), "mapped to Ocean / Air / Road / Rail")

    lookup = {name.lower(): name for name in carriers["carrier_name"]}
    matched = df["carrier_name"].str.lower().map(lookup)
    log.add("standardize", "Carrier name blank", (df["carrier_name"] == "").sum(),
            "set to 'Unknown'")
    df["carrier_name"] = matched.fillna("Unknown")
    return df


def parse_types(df: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    df = df.copy()
    for col in ["order_date", "promised_date", "ship_date", "delivery_date"]:
        alt = df[col].str.contains(r"[A-Za-z]", na=False).sum()
        df[col] = parse_mixed_dates(df[col])
        log.add("parse", f"{col}: DD-Mon-YYYY format", alt, "parsed alongside ISO dates")

    money = df["freight_cost_usd"].str.contains(r"\$", na=False).sum()
    df["freight_cost_usd"] = parse_money(df["freight_cost_usd"])
    log.add("parse", "Freight cost stored as currency text ($1,234.50)", money, "converted to number")

    for col in ["qty_ordered", "qty_delivered"]:
        df[col] = pd.to_numeric(df[col].replace("", np.nan), errors="coerce")
    return df


def deduplicate(df: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    n0 = len(df)
    df = df.drop_duplicates()
    log.add("dedupe", "Exact duplicate rows (re-sent EDI messages)", n0 - len(df), "dropped")
    n1 = len(df)
    df = df.drop_duplicates(subset="shipment_id", keep="first")
    log.add("dedupe", "Same shipment_id with different values", n1 - len(df), "kept first")
    return df


def validate(df: pd.DataFrame, products: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    cutoff = pd.Timestamp(config.DATA_CUTOFF)
    lt = (df["delivery_date"] - df["order_date"]).dt.days
    rules = {
        "SKU not in product master (orphan key)": ~df["sku"].isin(products["sku"]),
        "Missing or non-positive order quantity": ~(df["qty_ordered"] > 0),
        "Delivery date before order date": lt < 0,
        f"Lead time > {config.MAX_PLAUSIBLE_LEAD_TIME} days (date typo)":
            lt > config.MAX_PLAUSIBLE_LEAD_TIME,
        "Delivery date after the extract date": df["delivery_date"] > cutoff,
        "No delivery date although promise is long past":
            df["delivery_date"].isna()
            & (df["promised_date"] < cutoff - pd.Timedelta(days=config.OPEN_ORDER_GRACE_DAYS)),
    }
    bad = pd.Series(False, index=df.index)
    for rule, mask in rules.items():
        mask = mask.fillna(False) & ~bad          # count each row under its first failing rule
        log.add("validate", rule, mask.sum(), "dropped (data error)")
        bad |= mask
    return df[~bad].copy()


def derive_metrics(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    delivered = df["delivery_date"].notna()
    df["status"] = np.where(delivered, "DELIVERED", "OPEN")
    df["lead_time_days"] = (df["delivery_date"] - df["order_date"]).dt.days
    df["transit_days"] = (df["delivery_date"] - df["ship_date"]).dt.days
    df["delay_days"] = (df["delivery_date"] - df["promised_date"]).dt.days

    on_time = df["delay_days"] <= config.ON_TIME_TOLERANCE_DAYS
    in_full = df["qty_delivered"] >= df["qty_ordered"] * config.IN_FULL_TOLERANCE
    # Flags are only defined for delivered lines; open lines stay NULL.
    df["is_on_time"] = np.where(delivered, on_time.astype(int), np.nan)
    df["is_in_full"] = np.where(delivered, in_full.astype(int), np.nan)
    df["is_otif"] = np.where(delivered, (on_time & in_full).astype(int), np.nan)
    df["fill_rate"] = np.where(delivered, np.minimum(df["qty_delivered"] / df["qty_ordered"], 1.0), np.nan)
    return df


def flag_lead_time_outliers(df: pd.DataFrame, min_group: int = 30) -> pd.DataFrame:
    """Flag lead-time outliers within each route (origin port -> DC, by mode).

    A row is an outlier only when BOTH tests agree:
      * IQR fence:        x < Q1 - 1.5*IQR  or  x > Q3 + 1.5*IQR
      * Modified z-score: 0.6745 * |x - median| / MAD > 3.5
    Requiring consensus keeps the long right tail of ocean freight from being
    flagged wholesale. Routes with fewer than `min_group` deliveries fall back
    to statistics for their transport mode.
    """
    df = df.copy()
    d = df[df["status"] == "DELIVERED"]
    route = d["origin_port"] + "|" + d["warehouse_code"] + "|" + d["transport_mode"]
    sizes = route.map(route.value_counts())
    group = route.where(sizes >= min_group, "MODE|" + d["transport_mode"])

    x = d["lead_time_days"].astype(float)
    g = x.groupby(group)
    q1, q3, med = g.transform("quantile", 0.25), g.transform("quantile", 0.75), g.transform("median")
    iqr = q3 - q1
    iqr_flag = (x < q1 - config.IQR_MULTIPLIER * iqr) | (x > q3 + config.IQR_MULTIPLIER * iqr)
    mad = (x - med).abs().groupby(group).transform("median").replace(0, np.nan)
    mod_z = 0.6745 * (x - med).abs() / mad
    mad_flag = mod_z > config.MAD_Z_THRESHOLD

    df["lt_iqr_flag"] = 0
    df["lt_mad_flag"] = 0
    df.loc[d.index, "lt_iqr_flag"] = iqr_flag.astype(int)
    df.loc[d.index, "lt_mad_flag"] = mad_flag.fillna(False).astype(int)
    df["is_lead_time_outlier"] = (df["lt_iqr_flag"] & df["lt_mad_flag"]).astype(int)
    return df


def impute_freight(df: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    df = df.copy()
    missing = df["freight_cost_usd"].isna()
    per_unit = df["freight_cost_usd"] / df["qty_ordered"]
    route_median = per_unit.groupby([df["origin_port"], df["warehouse_code"], df["transport_mode"]]
                                    ).transform("median")
    df["freight_imputed"] = missing.astype(int)
    df.loc[missing, "freight_cost_usd"] = (route_median * df["qty_ordered"])[missing].round(2)
    log.add("impute", "Missing freight cost", missing.sum(), "route median cost/unit x qty (flagged)")
    return df


def clean_shipments(raw: pd.DataFrame, products: pd.DataFrame, carriers: pd.DataFrame,
                    log: QualityLog) -> pd.DataFrame:
    log.add("load", "Raw shipment rows", len(raw), "loaded")
    df = standardize(raw, carriers, log)
    df = parse_types(df, log)
    df = deduplicate(df, log)
    df = validate(df, products, log)
    df = derive_metrics(df)
    df = flag_lead_time_outliers(df)
    d = df["status"] == "DELIVERED"
    log.add("outliers", "Lead time outlier - IQR fence", df.loc[d, "lt_iqr_flag"].sum(), "test only")
    log.add("outliers", "Lead time outlier - modified z (MAD)", df.loc[d, "lt_mad_flag"].sum(), "test only")
    log.add("outliers", "Lead time outlier - both tests agree", df["is_lead_time_outlier"].sum(),
            "kept, flagged, excluded from safety-stock sigma")
    df = impute_freight(df, log)
    log.add("output", "Clean shipment lines", len(df), "written")
    log.add("output", "...of which open (not yet delivered)", (~d).sum(), "excluded from OTIF")
    return df.sort_values("shipment_id").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #

def validate_inventory(inv: pd.DataFrame, log: QualityLog) -> pd.DataFrame:
    """The WMS export must satisfy opening + received - shipped = closing."""
    balance = inv["opening_on_hand"] + inv["units_received"] - inv["units_shipped"]
    broken = (balance != inv["closing_on_hand"]).sum()
    negative = (inv[["opening_on_hand", "closing_on_hand"]] < 0).any(axis=1).sum()
    over = (inv["units_shipped"] > inv["units_demanded"]).sum()
    log.add("inventory", "Weekly snapshot rows", len(inv), "loaded")
    log.add("inventory", "Stock balance equation broken", broken, "checked (expect 0)")
    log.add("inventory", "Negative on-hand", negative, "checked (expect 0)")
    log.add("inventory", "Shipped more than demanded", over, "checked (expect 0)")
    if broken or negative or over:
        raise ValueError("Inventory export failed validation; see data quality report")
    return inv


def run(raw_dir=config.RAW_DIR) -> tuple[dict[str, pd.DataFrame], QualityLog]:
    log = QualityLog()
    raw = load_raw(raw_dir)
    suppliers = clean_suppliers(raw["suppliers"], log)
    shipments = clean_shipments(raw["shipments"], raw["products"], raw["carriers"], log)
    inventory = validate_inventory(raw["inventory"], log)
    return {
        "shipments": shipments, "inventory": inventory, "products": raw["products"],
        "suppliers": suppliers, "warehouses": raw["warehouses"], "carriers": raw["carriers"],
    }, log
