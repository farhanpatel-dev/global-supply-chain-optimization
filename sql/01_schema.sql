-- Star schema for the supply chain warehouse.
-- Written for SQLite (used locally and in CI); it runs on PostgreSQL with the
-- type changes noted in comments (REAL -> NUMERIC, TEXT dates -> DATE).

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS fact_inventory_policy;
DROP TABLE IF EXISTS fact_inventory_weekly;
DROP TABLE IF EXISTS fact_shipments;
DROP TABLE IF EXISTS dim_route;
DROP TABLE IF EXISTS dim_carrier;
DROP TABLE IF EXISTS dim_warehouse;
DROP TABLE IF EXISTS dim_supplier;
DROP TABLE IF EXISTS dim_product;
DROP TABLE IF EXISTS dim_date;

-- ------------------------------------------------------------------ dimensions

CREATE TABLE dim_date (
    date_key      INTEGER PRIMARY KEY,          -- yyyymmdd
    date          TEXT NOT NULL,                -- DATE in PostgreSQL
    year          INTEGER NOT NULL,
    quarter       TEXT NOT NULL,
    month_num     INTEGER NOT NULL,
    month_name    TEXT NOT NULL,
    year_month    TEXT NOT NULL,
    week_start    TEXT NOT NULL,
    iso_week      INTEGER NOT NULL,
    day_of_week   TEXT NOT NULL,
    is_weekend    INTEGER NOT NULL
);

CREATE TABLE dim_product (
    product_key             INTEGER PRIMARY KEY,
    sku                     TEXT NOT NULL UNIQUE,
    product_name            TEXT NOT NULL,
    category                TEXT NOT NULL,
    supplier_id             TEXT NOT NULL,
    unit_cost_usd           REAL NOT NULL,
    unit_weight_kg          REAL NOT NULL,
    annual_consumption_usd  REAL NOT NULL,
    abc_class               TEXT NOT NULL CHECK (abc_class IN ('A', 'B', 'C'))
);

CREATE TABLE dim_supplier (
    supplier_key          INTEGER PRIMARY KEY,
    supplier_id           TEXT NOT NULL UNIQUE,
    supplier_name         TEXT NOT NULL,
    country               TEXT NOT NULL,
    region                TEXT NOT NULL,
    origin_port           TEXT NOT NULL,
    latitude              REAL NOT NULL,
    longitude             REAL NOT NULL,
    processing_days_mean  REAL NOT NULL
);

CREATE TABLE dim_warehouse (
    warehouse_key   INTEGER PRIMARY KEY,
    warehouse_code  TEXT NOT NULL UNIQUE,
    city            TEXT NOT NULL,
    country         TEXT NOT NULL,
    region          TEXT NOT NULL,
    latitude        REAL NOT NULL,
    longitude       REAL NOT NULL
);

CREATE TABLE dim_carrier (
    carrier_key   INTEGER PRIMARY KEY,           -- 0 = Unknown
    carrier_id    TEXT NOT NULL UNIQUE,
    carrier_name  TEXT NOT NULL,
    mode          TEXT NOT NULL
);

CREATE TABLE dim_route (
    route_key       INTEGER PRIMARY KEY,
    origin_port     TEXT NOT NULL,
    warehouse_code  TEXT NOT NULL,
    transport_mode  TEXT NOT NULL,
    origin_country  TEXT NOT NULL,
    origin_region   TEXT NOT NULL,
    origin_lat      REAL NOT NULL,
    origin_lon      REAL NOT NULL,
    dest_city       TEXT NOT NULL,
    dest_region     TEXT NOT NULL,
    dest_lat        REAL NOT NULL,
    dest_lon        REAL NOT NULL,
    distance_km     REAL NOT NULL,
    route_name      TEXT NOT NULL,
    lane            TEXT NOT NULL,
    UNIQUE (origin_port, warehouse_code, transport_mode)
);

-- ------------------------------------------------------------------ facts

-- Grain: one purchase-order line. Four role-playing dates point at dim_date.
CREATE TABLE fact_shipments (
    shipment_id           TEXT PRIMARY KEY,
    po_number             TEXT NOT NULL,
    order_date_key        INTEGER NOT NULL REFERENCES dim_date (date_key),
    promised_date_key     INTEGER NOT NULL REFERENCES dim_date (date_key),
    ship_date_key         INTEGER REFERENCES dim_date (date_key),
    delivery_date_key     INTEGER REFERENCES dim_date (date_key),   -- NULL while open
    product_key           INTEGER NOT NULL REFERENCES dim_product (product_key),
    supplier_key          INTEGER NOT NULL REFERENCES dim_supplier (supplier_key),
    warehouse_key         INTEGER NOT NULL REFERENCES dim_warehouse (warehouse_key),
    carrier_key           INTEGER NOT NULL REFERENCES dim_carrier (carrier_key),
    route_key             INTEGER NOT NULL REFERENCES dim_route (route_key),
    transport_mode        TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('DELIVERED', 'OPEN')),
    qty_ordered           INTEGER NOT NULL CHECK (qty_ordered > 0),
    qty_delivered         INTEGER,
    freight_cost_usd      REAL NOT NULL,
    freight_imputed       INTEGER NOT NULL,
    lead_time_days        INTEGER,
    transit_days          INTEGER,
    delay_days            INTEGER,
    is_on_time            INTEGER,
    is_in_full            INTEGER,
    is_otif               INTEGER,
    fill_rate             REAL,
    is_lead_time_outlier  INTEGER NOT NULL,
    order_value_usd       REAL NOT NULL
);

-- Grain: one SKU x DC x week (periodic snapshot; stock columns are semi-additive).
CREATE TABLE fact_inventory_weekly (
    snapshot_date_key    INTEGER NOT NULL REFERENCES dim_date (date_key),
    product_key          INTEGER NOT NULL REFERENCES dim_product (product_key),
    warehouse_key        INTEGER NOT NULL REFERENCES dim_warehouse (warehouse_key),
    opening_on_hand      INTEGER NOT NULL,
    units_received       INTEGER NOT NULL,
    units_demanded       INTEGER NOT NULL,
    units_shipped        INTEGER NOT NULL,
    closing_on_hand      INTEGER NOT NULL,
    inventory_value_usd  REAL NOT NULL,
    cogs_usd             REAL NOT NULL,
    lost_sales_units     INTEGER NOT NULL,
    is_stockout          INTEGER NOT NULL,
    PRIMARY KEY (snapshot_date_key, product_key, warehouse_key)
);

-- Grain: one SKU x DC. Output of the safety stock model.
CREATE TABLE fact_inventory_policy (
    product_key                 INTEGER NOT NULL REFERENCES dim_product (product_key),
    warehouse_key               INTEGER NOT NULL REFERENCES dim_warehouse (warehouse_key),
    abc_class                   TEXT NOT NULL,
    service_level               REAL NOT NULL,
    z                           REAL NOT NULL,
    d_avg                       REAL NOT NULL,
    sigma_d                     REAL NOT NULL,
    lt_avg                      REAL NOT NULL,
    lt_std                      REAL NOT NULL,
    lt_obs                      INTEGER NOT NULL,
    lt_std_incl_outliers        REAL NOT NULL,
    safety_stock                REAL NOT NULL,
    safety_stock_incl_outliers  REAL NOT NULL,
    reorder_point               REAL NOT NULL,
    cycle_stock                 REAL NOT NULL,
    target_avg_inventory        REAL NOT NULL,
    current_avg_on_hand         REAL NOT NULL,
    recent_stockout_weeks       INTEGER NOT NULL,
    unit_cost_usd               REAL NOT NULL,
    excess_units                REAL NOT NULL,
    excess_value_usd            REAL NOT NULL,
    stock_status                TEXT NOT NULL,
    PRIMARY KEY (product_key, warehouse_key)
);

CREATE INDEX ix_ship_promised ON fact_shipments (promised_date_key);
CREATE INDEX ix_ship_supplier ON fact_shipments (supplier_key);
CREATE INDEX ix_ship_route    ON fact_shipments (route_key);
CREATE INDEX ix_inv_product   ON fact_inventory_weekly (product_key, warehouse_key);
