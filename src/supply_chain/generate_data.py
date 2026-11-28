"""Generate a synthetic global inbound-logistics dataset.

The data imitates what you get from an ERP purchase-order extract plus a WMS
inventory export for a company that buys from ~36 suppliers in 14 countries and
stocks 8 distribution centres (DCs) on four continents.

Why synthetic: real multi-supplier logistics data is confidential. Generating it
lets us (a) reach a realistic size (50k+ purchase-order lines), (b) inject the
same defects found in real extracts, and (c) plant known bottlenecks so the
analysis can be checked against ground truth.

Planted effects (written to data/raw/_ground_truth.json):
  P1  Two Vietnamese suppliers shipping via Hai Phong have chronic production delays.
  P2  Port congestion: ocean freight into DC-LAX shipped 15 Jul - 31 Oct 2024 is +6-14 days.
  P3  One ocean carrier (Meridian Ocean Freight) short-ships far more lines than its peers.
  P4  Q4 demand peak (Nov-Dec roughly +30-35%).

Run:  python -m supply_chain.generate_data
"""

from __future__ import annotations

import json
from datetime import timedelta

import numpy as np
import pandas as pd

from . import config

# --------------------------------------------------------------------------- #
# Reference data
# --------------------------------------------------------------------------- #

WAREHOUSES = [
    # code, city, country, region, lat, lon
    ("DC-TOR", "Toronto", "Canada", "North America", 43.65, -79.38),
    ("DC-CHI", "Chicago", "United States", "North America", 41.88, -87.63),
    ("DC-LAX", "Los Angeles", "United States", "North America", 34.05, -118.24),
    ("DC-NYC", "Newark", "United States", "North America", 40.74, -74.17),
    ("DC-RTM", "Rotterdam", "Netherlands", "Europe", 51.92, 4.48),
    ("DC-FRA", "Frankfurt", "Germany", "Europe", 50.11, 8.68),
    ("DC-SIN", "Singapore", "Singapore", "Asia", 1.35, 103.82),
    ("DC-DXB", "Dubai", "United Arab Emirates", "Middle East", 25.20, 55.27),
]

PORTS = {
    "China": [("Shenzhen", 22.54, 114.06), ("Shanghai", 31.23, 121.47), ("Ningbo", 29.87, 121.54)],
    "Vietnam": [("Ho Chi Minh City", 10.82, 106.63), ("Hai Phong", 20.84, 106.69)],
    "India": [("Nhava Sheva", 18.95, 72.95), ("Chennai", 13.08, 80.27)],
    "Bangladesh": [("Chittagong", 22.36, 91.78)],
    "South Korea": [("Busan", 35.18, 129.08)],
    "Japan": [("Yokohama", 35.44, 139.64)],
    "Taiwan": [("Kaohsiung", 22.62, 120.30)],
    "Mexico": [("Monterrey", 25.69, -100.32)],
    "United States": [("Houston", 29.76, -95.37)],
    "Germany": [("Hamburg", 53.55, 9.99)],
    "Poland": [("Gdansk", 54.35, 18.65)],
    "Turkey": [("Istanbul", 41.01, 28.98)],
    "Italy": [("Genoa", 44.41, 8.93)],
    "Brazil": [("Santos", -23.96, -46.33)],
}

COUNTRY_REGION = {
    "China": "Asia", "Vietnam": "Asia", "India": "Asia", "Bangladesh": "Asia",
    "South Korea": "Asia", "Japan": "Asia", "Taiwan": "Asia",
    "Mexico": "North America", "United States": "North America",
    "Germany": "Europe", "Poland": "Europe", "Turkey": "Europe", "Italy": "Europe",
    "Brazil": "South America",
}

# How the same country shows up in the raw supplier master (inconsistent entry).
COUNTRY_SPELLINGS = {
    "Vietnam": ["Vietnam", "Viet Nam"],
    "United States": ["United States", "USA", "U.S."],
    "South Korea": ["South Korea", "Korea, Republic of"],
    "Turkey": ["Turkey", "Turkiye"],
}

SUPPLIER_PLAN = [
    ("China", 8), ("Vietnam", 4), ("India", 4), ("Bangladesh", 2), ("South Korea", 2),
    ("Japan", 2), ("Taiwan", 2), ("Mexico", 3), ("United States", 3), ("Germany", 2),
    ("Poland", 1), ("Turkey", 1), ("Italy", 1), ("Brazil", 1),
]

CATEGORIES = {
    "Electronics": dict(
        countries=["China", "Taiwan", "South Korea", "Japan", "Vietnam"],
        cost=(40, 400), weight=(0.3, 4.0), share=0.22, high_value=True,
        items=["Wireless Earbuds", "Smart Speaker", "USB-C Hub", "Power Bank", "LED Monitor",
               "Action Camera", "Bluetooth Keyboard", "Smart Watch", "Router", "Tablet Case"]),
    "Apparel": dict(
        countries=["Bangladesh", "Vietnam", "India", "Turkey", "China"],
        cost=(5, 60), weight=(0.2, 1.2), share=0.20, high_value=False,
        items=["Cotton T-Shirt", "Denim Jacket", "Running Shorts", "Wool Sweater", "Rain Jacket",
               "Chino Pants", "Hoodie", "Polo Shirt", "Leggings", "Socks 6-Pack"]),
    "Home & Kitchen": dict(
        countries=["China", "India", "Poland", "Italy", "Mexico"],
        cost=(8, 120), weight=(0.5, 8.0), share=0.18, high_value=False,
        items=["Cookware Set", "Ceramic Mug", "Chef Knife", "Storage Jar", "Bath Towel",
               "Table Lamp", "Cutting Board", "Blender", "Bed Sheet Set", "Wall Clock"]),
    "Industrial Parts": dict(
        countries=["Germany", "United States", "Japan", "Mexico", "China"],
        cost=(15, 300), weight=(0.5, 15.0), share=0.15, high_value=False,
        items=["Ball Bearing", "Hydraulic Valve", "Torque Wrench", "Steel Fastener Kit",
               "Pressure Gauge", "Drive Belt", "Pneumatic Fitting", "Gear Motor", "Seal Kit",
               "Flow Sensor"]),
    "Health & Beauty": dict(
        countries=["United States", "South Korea", "Italy", "India"],
        cost=(3, 50), weight=(0.1, 1.0), share=0.13, high_value=True,
        items=["Face Serum", "Sunscreen SPF50", "Hair Dryer", "Electric Toothbrush", "Lip Balm",
               "Shampoo", "Moisturizer", "Vitamin C Tablets", "Hand Cream", "Beard Trimmer"]),
    "Automotive": dict(
        countries=["Mexico", "Germany", "Japan", "Brazil", "China"],
        cost=(20, 250), weight=(1.0, 20.0), share=0.12, high_value=False,
        items=["Brake Pad Set", "Oil Filter", "Wiper Blades", "Spark Plug Set", "Air Filter",
               "LED Headlight", "Floor Mats", "Car Battery", "Radiator Hose", "Alternator"]),
}

CARRIERS = [
    # id, name, mode, share within mode, short-ship probability
    ("CR-01", "Bluewater Lines", "Ocean", 0.40, 0.03),
    ("CR-02", "Pacific Crest Shipping", "Ocean", 0.35, 0.03),
    ("CR-03", "Meridian Ocean Freight", "Ocean", 0.25, 0.15),   # planted P3
    ("CR-04", "SkyBridge Air Cargo", "Air", 0.55, 0.02),
    ("CR-05", "AeroLink Express", "Air", 0.45, 0.02),
    ("CR-06", "TransRoute Logistics", "Road", 0.60, 0.03),
    ("CR-07", "Northline Freight", "Road", 0.40, 0.03),
    ("CR-08", "Silk Rail Express", "Rail", 1.00, 0.04),
]

MODE_SPELLINGS = {
    "Ocean": ["OCEAN", "Sea", "sea freight", "ocean "],
    "Air": ["AIR", "Air Freight", "air"],
    "Road": ["Truck", "TRUCK", "road"],
    "Rail": ["RAIL", "Train", "rail"],
}

# Monthly demand index; Nov-Dec is the planted Q4 peak (P4).
SEASONALITY = np.array([0.85, 0.85, 0.95, 1.00, 1.00, 1.00, 1.00, 1.05, 1.05, 1.10, 1.30, 1.35])

REVIEW_PERIOD_DAYS = 11        # each SKU-DC is replenished every 11 days
CONGESTION_START = pd.Timestamp("2024-07-15")
CONGESTION_END = pd.Timestamp("2024-10-31")

NAME_PREFIX = ["Golden", "Pacific", "Summit", "Harbor", "Lotus", "Northstar", "Bright", "Silverline",
               "Crestview", "Orchid", "Redwood", "Jade", "Atlas", "Coastal", "Sunrise", "Granite",
               "Bluefield", "Maple", "Horizon", "Ironwood", "Delta", "Pioneer", "Vertex", "Cedar",
               "Falcon", "Oakridge", "Riverstone", "Sapphire", "Westgate", "Keystone", "Lumen",
               "Monarch", "Nimbus", "Quartz", "Tidewater", "Zenith"]
NAME_NOUN = ["Manufacturing", "Industries", "Components", "Trading", "Goods", "Works", "Exports"]
NAME_SUFFIX = ["Co.", "Ltd.", "Group", "Inc.", "Corp."]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (works on scalars or numpy arrays)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def primary_mode(origin_region: str, dest_region: str, origin_country: str,
                 high_value: bool, rng: np.random.Generator) -> str:
    """Pick the usual transport mode for a supplier -> DC lane."""
    if origin_region == dest_region and origin_region in ("North America", "Europe"):
        return "Road"
    if origin_country == "China" and dest_region == "Europe" and rng.random() < 0.30:
        return "Rail"
    if high_value and rng.random() < 0.20:
        return "Air"
    return "Ocean"


def transit_base(mode: np.ndarray, dist: np.ndarray) -> np.ndarray:
    """Deterministic part of door-to-door transit time, in days."""
    out = np.empty(len(mode))
    m = mode == "Ocean"
    out[m] = 7 + dist[m] * 1.3 / 650          # port dwell + sea route ~30% longer than great circle
    m = mode == "Air"
    out[m] = 2 + dist[m] / 8000
    m = mode == "Road"
    out[m] = 1 + dist[m] * 1.2 / 650
    m = mode == "Rail"
    out[m] = 4 + dist[m] * 1.2 / 700
    return out


GAMMA_NOISE = {"Ocean": (2.0, 1.5), "Air": (2.0, 0.5), "Road": (1.5, 0.6), "Rail": (2.0, 1.0)}
FREIGHT_RATE = {  # USD per kg: fixed + per km
    "Ocean": (0.15, 0.00002), "Air": (2.80, 0.00030),
    "Road": (0.10, 0.00020), "Rail": (0.35, 0.00003),
}


# --------------------------------------------------------------------------- #
# Master data
# --------------------------------------------------------------------------- #

def build_warehouses() -> pd.DataFrame:
    return pd.DataFrame(WAREHOUSES, columns=["warehouse_code", "city", "country", "region",
                                             "latitude", "longitude"])


def build_suppliers(rng: np.random.Generator) -> tuple[pd.DataFrame, list[str]]:
    rows, planted, n = [], [], 0
    names = rng.permutation(NAME_PREFIX)
    for country, count in SUPPLIER_PLAN:
        ports = PORTS[country]
        for i in range(count):
            n += 1
            port, lat, lon = ports[i % len(ports)]
            sid = f"SUP-{n:03d}"
            delay_prob, delay_mean = rng.uniform(0.03, 0.10), rng.uniform(2, 5)
            if country == "Vietnam" and port == "Hai Phong":   # planted P1
                delay_prob, delay_mean = 0.35, 9.0
                planted.append(sid)
            spelling = COUNTRY_SPELLINGS.get(country, [country])
            rows.append(dict(
                supplier_id=sid,
                supplier_name=f"{names[n - 1]} {rng.choice(NAME_NOUN)} {rng.choice(NAME_SUFFIX)}",
                country=spelling[i % len(spelling)],
                origin_port=port, latitude=lat, longitude=lon,
                processing_days_mean=round(float(rng.uniform(5, 14)), 1),
                _delay_prob=delay_prob, _delay_mean=delay_mean, _country=country,
            ))
    return pd.DataFrame(rows), planted


def build_products(rng: np.random.Generator, suppliers: pd.DataFrame, n_products: int = 240):
    cats = list(CATEGORIES)
    shares = np.array([CATEGORIES[c]["share"] for c in cats])
    rows = []
    for i in range(n_products):
        cat = cats[rng.choice(len(cats), p=shares / shares.sum())]
        spec = CATEGORIES[cat]
        eligible = suppliers[suppliers["_country"].isin(spec["countries"])]
        sup = eligible.iloc[rng.integers(len(eligible))]
        lo, hi = spec["cost"]
        wlo, whi = spec["weight"]
        rows.append(dict(
            sku=f"SKU-{10001 + i}",
            product_name=f"{rng.choice(spec['items'])} {rng.choice(list('ABCDEFGHKMRSTX'))}{rng.integers(10, 99)}",
            category=cat,
            supplier_id=sup["supplier_id"],
            unit_cost_usd=round(float(np.exp(rng.uniform(np.log(lo), np.log(hi)))), 2),
            unit_weight_kg=round(float(rng.uniform(wlo, whi)), 2),
            _high_value=spec["high_value"],
        ))
    return pd.DataFrame(rows)


def build_carriers() -> pd.DataFrame:
    return pd.DataFrame(CARRIERS, columns=["carrier_id", "carrier_name", "mode",
                                           "_share", "_short_prob"])


# --------------------------------------------------------------------------- #
# Transactions
# --------------------------------------------------------------------------- #

def build_lanes(rng, products, suppliers, warehouses, carriers) -> pd.DataFrame:
    """One row per SKU x DC that is stocked, with its replenishment lane."""
    sup = suppliers.set_index("supplier_id")
    wh = warehouses.set_index("warehouse_code")
    rows = []
    for _, p in products.iterrows():
        k = rng.choice([2, 3, 4, 5], p=[0.2, 0.35, 0.3, 0.15])
        s = sup.loc[p["supplier_id"]]
        for code in rng.choice(wh.index, size=k, replace=False):
            w = wh.loc[code]
            mode = primary_mode(COUNTRY_REGION[s["_country"]], w["region"], s["_country"],
                                p["_high_value"], rng)
            cands = carriers[carriers["mode"] == mode]
            carrier = cands.iloc[rng.choice(len(cands), p=cands["_share"] / cands["_share"].sum())]
            mu = float(np.clip(rng.lognormal(np.log(25), 0.6) * (50 / p["unit_cost_usd"]) ** 0.35, 1, 300))
            rows.append(dict(
                sku=p["sku"], warehouse_code=code, supplier_id=p["supplier_id"],
                primary_mode=mode, primary_carrier=carrier["carrier_name"],
                distance_km=float(haversine_km(s["latitude"], s["longitude"], w["latitude"], w["longitude"])),
                daily_demand_mean=mu, demand_cv=float(rng.uniform(0.2, 0.5)),
                order_bias=float(rng.uniform(0.97, 1.04)),
            ))
    return pd.DataFrame(rows)


def build_shipments(rng, lanes, products, suppliers, carriers) -> pd.DataFrame:
    """Simulate purchase-order lines (the 'true', clean values)."""
    start, end = pd.Timestamp(config.START_DATE), pd.Timestamp(config.END_DATE)
    horizon = (end - start).days + 1

    # Order calendar: every lane orders every REVIEW_PERIOD_DAYS from a random offset.
    lane_idx, order_offsets = [], []
    for i in range(len(lanes)):
        days = np.arange(rng.integers(REVIEW_PERIOD_DAYS), horizon, REVIEW_PERIOD_DAYS)
        lane_idx.append(np.full(len(days), i))
        order_offsets.append(days)
    lane_idx = np.concatenate(lane_idx)
    order_date = start + pd.to_timedelta(np.concatenate(order_offsets), unit="D")
    n = len(lane_idx)

    ln = lanes.iloc[lane_idx].reset_index(drop=True)
    prod = products.set_index("sku").loc[ln["sku"]].reset_index()
    sup = suppliers.set_index("supplier_id").loc[ln["supplier_id"]].reset_index()

    # Quantity: cover the next review period of seasonal demand.
    season = SEASONALITY[order_date.month - 1]
    raw_qty = (ln["daily_demand_mean"].to_numpy() * REVIEW_PERIOD_DAYS * season
               * ln["order_bias"].to_numpy() * rng.lognormal(0, 0.12, n))
    pack = np.where(raw_qty >= 100, 10, 1)
    qty = np.maximum(pack, np.ceil(raw_qty / pack) * pack).astype(int)

    # Mode / carrier, with ~4% of long-haul lines expedited by air.
    mode = ln["primary_mode"].to_numpy().copy()
    carrier = ln["primary_carrier"].to_numpy().copy()
    expedite = (rng.random(n) < 0.04) & np.isin(mode, ["Ocean", "Rail"])
    mode[expedite] = "Air"
    air = carriers[carriers["mode"] == "Air"]
    carrier[expedite] = rng.choice(air["carrier_name"], size=expedite.sum(),
                                   p=air["_share"] / air["_share"].sum())

    dist = ln["distance_km"].to_numpy()
    base = transit_base(mode, dist)
    noise = np.zeros(n)
    gamma_mean = np.zeros(n)
    for m, (shape, scale) in GAMMA_NOISE.items():
        idx = mode == m
        noise[idx] = rng.gamma(shape, scale, idx.sum())
        gamma_mean[idx] = shape * scale

    proc_mean = sup["processing_days_mean"].to_numpy()
    processing = np.maximum(1, np.round(rng.normal(proc_mean, 1.5 + 0.1 * proc_mean)))
    delayed = rng.random(n) < sup["_delay_prob"].to_numpy()
    processing += np.where(delayed, np.round(rng.gamma(2.0, sup["_delay_mean"].to_numpy() / 2)), 0)

    ship_date = order_date + pd.to_timedelta(processing, unit="D")
    transit = base + noise
    congested = ((mode == "Ocean") & (ln["warehouse_code"].to_numpy() == "DC-LAX")
                 & (ship_date >= CONGESTION_START) & (ship_date <= CONGESTION_END))
    transit += np.where(congested, rng.uniform(6, 14, n), 0)             # planted P2
    delivery_date = ship_date + pd.to_timedelta(np.round(transit), unit="D")

    buffer = np.where(np.isin(mode, ["Ocean", "Rail"]), 2, 1)
    quoted = np.round(proc_mean + base + gamma_mean + buffer)
    promised_date = order_date + pd.to_timedelta(quoted, unit="D")

    # In-full: short shipments depend on the carrier (planted P3) and supplier.
    short_p = carriers.set_index("carrier_name").loc[carrier, "_short_prob"].to_numpy()
    short_p = short_p + np.where(sup["_delay_prob"].to_numpy() > 0.3, 0.03, 0)
    short = rng.random(n) < short_p
    qty_delivered = qty.copy()
    qty_delivered[short] = np.floor(qty[short] * rng.uniform(0.6, 0.97, short.sum())).astype(int)
    over = ~short & (rng.random(n) < 0.005)
    qty_delivered[over] = np.ceil(qty[over] * 1.02).astype(int)

    rate_fixed = np.array([FREIGHT_RATE[m][0] for m in mode])
    rate_km = np.array([FREIGHT_RATE[m][1] for m in mode])
    kg = qty * prod["unit_weight_kg"].to_numpy()
    freight = 150 + kg * (rate_fixed + rate_km * dist) * np.where(congested, 1.25, 1.0)

    df = pd.DataFrame(dict(
        po_number=[f"PO-{d.year}-{i:06d}" for i, d in zip(range(1, n + 1), order_date)],
        sku=ln["sku"], supplier_id=ln["supplier_id"], origin_port=sup["origin_port"],
        warehouse_code=ln["warehouse_code"], transport_mode=mode, carrier_name=carrier,
        order_date=order_date, promised_date=promised_date, ship_date=ship_date,
        delivery_date=delivery_date, qty_ordered=qty, qty_delivered=qty_delivered,
        freight_cost_usd=np.round(freight, 2),
    ))
    df = df.sort_values(["order_date", "sku", "warehouse_code"]).reset_index(drop=True)
    df.insert(0, "shipment_id", [f"SHP-{i:07d}" for i in range(1, len(df) + 1)])

    # Not delivered by the extract date -> open order, delivery fields empty.
    cutoff = pd.Timestamp(config.DATA_CUTOFF)
    open_ = df["delivery_date"] > cutoff
    df.loc[open_, ["delivery_date"]] = pd.NaT
    df["qty_delivered"] = df["qty_delivered"].astype("Int64")
    df.loc[open_, "qty_delivered"] = pd.NA
    df.loc[df["ship_date"] > cutoff, "ship_date"] = pd.NaT
    return df


def simulate_inventory(rng, lanes, shipments) -> pd.DataFrame:
    """Weekly WMS snapshot per SKU x DC: receipts come from the delivered shipments."""
    start = pd.Timestamp(config.START_DATE)
    n_weeks = ((pd.Timestamp(config.END_DATE) - start).days + 1) // 7     # 104 full weeks
    week_starts = start + pd.to_timedelta(np.arange(n_weeks) * 7, unit="D")
    key = lanes["sku"] + "|" + lanes["warehouse_code"]
    lane_pos = pd.Series(np.arange(len(lanes)), index=key)

    delivered = shipments.dropna(subset=["delivery_date"])
    wk = ((delivered["delivery_date"] - start).dt.days // 7).to_numpy()
    keep = wk < n_weeks
    li = lane_pos.loc[(delivered["sku"] + "|" + delivered["warehouse_code"]).to_numpy()].to_numpy()
    receipts = np.zeros((len(lanes), n_weeks))
    np.add.at(receipts, (li[keep], wk[keep]), delivered["qty_delivered"].to_numpy(dtype=float)[keep])

    mu = lanes["daily_demand_mean"].to_numpy()[:, None]
    cv = lanes["demand_cv"].to_numpy()[:, None]
    season = SEASONALITY[(week_starts + timedelta(days=3)).month - 1][None, :]
    demand = np.maximum(0, np.round(rng.normal(mu * 7 * season, cv * mu * np.sqrt(7),
                                               (len(lanes), n_weeks))))

    # Start with enough stock to cover the first lead time plus one cycle and a week.
    est_lt = transit_base(lanes["primary_mode"].to_numpy(), lanes["distance_km"].to_numpy()) + 12
    on_hand = np.round(mu[:, 0] * (est_lt + REVIEW_PERIOD_DAYS + 7))
    opening = np.zeros_like(receipts)
    shipped = np.zeros_like(receipts)
    closing = np.zeros_like(receipts)
    for t in range(n_weeks):
        opening[:, t] = on_hand
        available = on_hand + receipts[:, t]
        shipped[:, t] = np.minimum(demand[:, t], available)
        on_hand = available - shipped[:, t]
        closing[:, t] = on_hand

    n_lanes = len(lanes)
    return pd.DataFrame(dict(
        week_start_date=np.tile(week_starts, n_lanes),
        sku=np.repeat(lanes["sku"].to_numpy(), n_weeks),
        warehouse_code=np.repeat(lanes["warehouse_code"].to_numpy(), n_weeks),
        opening_on_hand=opening.ravel().astype(int),
        units_received=receipts.ravel().astype(int),
        units_demanded=demand.ravel().astype(int),
        units_shipped=shipped.ravel().astype(int),
        closing_on_hand=closing.ravel().astype(int),
    ))


# --------------------------------------------------------------------------- #
# Defect injection: make the extract look like a real one
# --------------------------------------------------------------------------- #

def _fmt_dates(series: pd.Series, alt_mask: np.ndarray) -> pd.Series:
    iso = series.dt.strftime("%Y-%m-%d")
    alt = series.dt.strftime("%d-%b-%Y")
    out = iso.where(~alt_mask, alt)
    return out.where(series.notna(), "")


def inject_defects(rng, df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = df.copy()
    n = len(df)
    log = {}

    def pick(frac):
        return rng.random(n) < frac

    # Entry errors on dates.
    swap = pick(0.002) & df["delivery_date"].notna()
    df.loc[swap, "delivery_date"] = df.loc[swap, "order_date"] - pd.to_timedelta(
        rng.integers(3, 30, swap.sum()), unit="D")
    log["delivery_before_order"] = int(swap.sum())

    typo = pick(0.003) & df["delivery_date"].notna() & ~swap
    df.loc[typo, "delivery_date"] = df.loc[typo, "delivery_date"] + pd.DateOffset(years=1)
    log["delivery_year_typo"] = int(typo.sum())

    cutoff = pd.Timestamp(config.DATA_CUTOFF)
    old = df["promised_date"] < cutoff - pd.Timedelta(days=config.OPEN_ORDER_GRACE_DAYS)
    lost = pick(0.004) & df["delivery_date"].notna() & old & ~swap & ~typo
    df.loc[lost, "delivery_date"] = pd.NaT
    log["missing_delivery_date"] = int(lost.sum())

    neg = pick(0.001)
    df.loc[neg, "qty_ordered"] = -df.loc[neg, "qty_ordered"]
    log["negative_qty"] = int(neg.sum())

    orphan = pick(0.001)
    df.loc[orphan, "sku"] = [f"SKU-{x}" for x in rng.integers(90000, 99999, orphan.sum())]
    log["unknown_sku"] = int(orphan.sum())

    # Text formatting noise.
    out = df.astype({"qty_ordered": "Int64"}).copy()
    for col in ["order_date", "promised_date", "ship_date", "delivery_date"]:
        out[col] = _fmt_dates(df[col], pick(0.15))
    log["alt_date_format_rows"] = "~15% per date column"

    variant = pick(0.10)
    out["transport_mode"] = [rng.choice(MODE_SPELLINGS[m]) if v else m
                             for m, v in zip(df["transport_mode"], variant)]
    log["mode_label_variants"] = int(variant.sum())

    money = pick(0.20)
    cost = df["freight_cost_usd"].map(lambda x: f"{x:.2f}")
    out["freight_cost_usd"] = cost.where(~money, df["freight_cost_usd"].map(lambda x: f"${x:,.2f}"))
    no_cost = pick(0.005)
    out.loc[no_cost, "freight_cost_usd"] = ""
    log["missing_freight_cost"] = int(no_cost.sum())

    no_carrier = pick(0.01)
    out.loc[no_carrier, "carrier_name"] = ""
    log["missing_carrier"] = int(no_carrier.sum())

    ws = pick(0.02)
    out.loc[ws, "supplier_id"] = " " + out.loc[ws, "supplier_id"].str.lower() + " "
    log["supplier_id_whitespace_case"] = int(ws.sum())

    # Duplicates: re-sent EDI messages, some with different casing.
    dup_exact = out.sample(frac=0.015, random_state=int(rng.integers(1e9)))
    dup_near = out.sample(frac=0.005, random_state=int(rng.integers(1e9))).copy()
    dup_near["warehouse_code"] = dup_near["warehouse_code"].str.lower()
    dup_near["carrier_name"] = dup_near["carrier_name"].str.upper()
    log["exact_duplicates"] = len(dup_exact)
    log["near_duplicates"] = len(dup_near)
    out = pd.concat([out, dup_exact, dup_near]).sample(frac=1, random_state=7).reset_index(drop=True)
    return out, log


# --------------------------------------------------------------------------- #

def main(seed: int = config.SEED) -> dict:
    rng = np.random.default_rng(seed)
    config.RAW_DIR.mkdir(parents=True, exist_ok=True)

    warehouses = build_warehouses()
    suppliers, planted_suppliers = build_suppliers(rng)
    products = build_products(rng, suppliers)
    carriers = build_carriers()
    lanes = build_lanes(rng, products, suppliers, warehouses, carriers)
    shipments = build_shipments(rng, lanes, products, suppliers, carriers)
    inventory = simulate_inventory(rng, lanes, shipments)
    raw, defect_log = inject_defects(rng, shipments)

    public = lambda d: d[[c for c in d.columns if not c.startswith("_")]]  # noqa: E731
    public(warehouses).to_csv(config.RAW_DIR / "warehouses.csv", index=False)
    public(suppliers).to_csv(config.RAW_DIR / "suppliers.csv", index=False)
    public(products).to_csv(config.RAW_DIR / "products.csv", index=False)
    public(carriers).to_csv(config.RAW_DIR / "carriers.csv", index=False)
    raw.to_csv(config.RAW_DIR / "shipments_raw.csv", index=False)
    inventory.to_csv(config.RAW_DIR / "inventory_weekly.csv", index=False)

    truth = {
        "seed": seed,
        "clean_shipment_lines": len(shipments),
        "raw_shipment_rows": len(raw),
        "sku_dc_lanes": len(lanes),
        "planted": {
            "P1_delayed_suppliers": planted_suppliers,
            "P2_congestion": {"warehouse": "DC-LAX", "mode": "Ocean",
                              "ship_window": [str(CONGESTION_START.date()), str(CONGESTION_END.date())],
                              "extra_days": [6, 14]},
            "P3_short_shipping_carrier": "Meridian Ocean Freight",
            "P4_seasonality": SEASONALITY.round(2).tolist(),
        },
        "injected_defects": defect_log,
    }
    (config.RAW_DIR / "_ground_truth.json").write_text(json.dumps(truth, indent=2))
    print(f"shipments: {len(raw):,} raw rows ({len(shipments):,} true lines), "
          f"lanes: {len(lanes)}, inventory rows: {len(inventory):,}")
    return truth


if __name__ == "__main__":
    main()
