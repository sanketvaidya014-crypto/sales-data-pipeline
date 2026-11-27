-- Portable DDL: runs unchanged on SQLite and PostgreSQL.
-- Layers:  stg_*  (landing, truncated every load)
--          fact_* (warehouse, upserted by business key)
--          etl_run_log / dq_check_results (observability)

CREATE TABLE IF NOT EXISTS stg_sales (
    sale_key       TEXT PRIMARY KEY,
    order_id       TEXT NOT NULL,
    order_date     DATE NOT NULL,
    customer_id    TEXT NOT NULL,
    product_id     TEXT NOT NULL,
    category       TEXT NOT NULL,
    region         TEXT NOT NULL,
    payment_type   TEXT NOT NULL,
    status         TEXT NOT NULL,
    quantity       INTEGER NOT NULL,
    unit_price     NUMERIC(12,2) NOT NULL,
    discount       NUMERIC(5,4) NOT NULL,
    gross_revenue  NUMERIC(14,2) NOT NULL,
    net_revenue    NUMERIC(14,2) NOT NULL,
    order_month    TEXT NOT NULL,
    order_week     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_sales (
    sale_key       TEXT PRIMARY KEY,
    order_id       TEXT NOT NULL,
    order_date     DATE NOT NULL,
    customer_id    TEXT NOT NULL,
    product_id     TEXT NOT NULL,
    category       TEXT NOT NULL,
    region         TEXT NOT NULL,
    payment_type   TEXT NOT NULL,
    status         TEXT NOT NULL,
    quantity       INTEGER NOT NULL,
    unit_price     NUMERIC(12,2) NOT NULL,
    discount       NUMERIC(5,4) NOT NULL,
    gross_revenue  NUMERIC(14,2) NOT NULL,
    net_revenue    NUMERIC(14,2) NOT NULL,
    order_month    TEXT NOT NULL,
    order_week     TEXT NOT NULL,
    loaded_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stg_expenses (
    expense_id     TEXT PRIMARY KEY,
    expense_date   DATE NOT NULL,
    category       TEXT NOT NULL,
    vendor         TEXT NOT NULL,
    amount         NUMERIC(14,2) NOT NULL,
    expense_month  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_expenses (
    expense_id     TEXT PRIMARY KEY,
    expense_date   DATE NOT NULL,
    category       TEXT NOT NULL,
    vendor         TEXT NOT NULL,
    amount         NUMERIC(14,2) NOT NULL,
    expense_month  TEXT NOT NULL,
    loaded_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS etl_run_log (
    run_id         TEXT PRIMARY KEY,
    file_name      TEXT NOT NULL,
    file_hash      TEXT NOT NULL,
    dataset        TEXT NOT NULL,
    status         TEXT NOT NULL,
    rows_read      INTEGER,
    rows_rejected  INTEGER,
    rows_deduped   INTEGER,
    rows_loaded    INTEGER,
    message        TEXT,
    started_at     TIMESTAMP,
    finished_at    TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dq_check_results (
    run_id         TEXT NOT NULL,
    dataset        TEXT NOT NULL,
    check_name     TEXT NOT NULL,
    severity       TEXT NOT NULL,
    violations     INTEGER NOT NULL,
    passed         INTEGER NOT NULL,
    checked_at     TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_fact_sales_date     ON fact_sales (order_date);
CREATE INDEX IF NOT EXISTS idx_fact_sales_customer ON fact_sales (customer_id);
CREATE INDEX IF NOT EXISTS idx_fact_expenses_date  ON fact_expenses (expense_date);
CREATE INDEX IF NOT EXISTS idx_etl_run_hash        ON etl_run_log (file_hash, status);
