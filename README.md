# Sales Data Pipeline: CSV → SQL → Dashboard-ready KPIs

An automated, idempotent data pipeline. Drop daily sales/expense CSV files in a folder; the pipeline validates and cleans them, loads them into a SQL warehouse through a staging layer with data-quality gates, exposes KPI views for BI tools, and writes a daily or weekly report.

```mermaid
flowchart LR
    A[data/incoming/*.csv] --> B[pandas: validate, clean, dedupe]
    B -->|bad rows + reason| R[data/rejected/]
    B --> C[(stg_* staging)]
    C --> D{SQL data-quality checks}
    D -->|error: rollback| F[data/failed/]
    D -->|pass| E[(fact_* warehouse upsert)]
    E --> V[SQL views: KPI layer]
    V --> P[Daily / weekly report .md]
    V --> X[CSV exports for Power BI / Excel]
    V --> BI[Metabase / Power BI / Superset]
```

## Quick start (about 2 minutes, SQLite, no server needed)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python scripts/generate_sample_data.py --days 21       # messy demo CSVs → data/incoming/
python -m pipeline.run --report weekly                 # ingest + weekly report
python -m pipeline.run --report none                   # run again: every file is skipped (idempotent)
```

Outputs:

| Path | What it is |
|---|---|
| `data/warehouse.db` | SQLite warehouse (`fact_*`, `vw_*`, `etl_run_log`, `dq_check_results`) |
| `data/reports/daily_<date>.md`, `weekly_<date>.md` | Human-readable KPI report with period-over-period deltas |
| `data/exports/vw_*.csv` | Snapshot of each KPI view, refreshed every run (plug into Power BI/Excel) |
| `data/rejected/*_rejected.csv` | Rows that failed validation, each with a `reject_reason` |
| `data/processed/`, `data/failed/` | Archived input files |
| `logs/pipeline.log` | Rotating run log |

## Using your own data

Name files with a prefix, `sales_*.csv` or `expenses_*.csv`, and place them in `data/incoming/`.

**sales** (one row per order line). Required: `order_id, order_date, customer_id, product_id, category, region, payment_type, status, quantity, unit_price`. Optional: `discount` (a fraction from 0 to 1; blank means 0).

**expenses**. Required: `expense_id, expense_date, category, vendor, amount`.

`status` is normalised to `completed | cancelled | returned` (aliases such as `delivered`, `canceled`, `refunded` are mapped). Column names are case- and space-insensitive. Dates may arrive in mixed formats, but ambiguous `03/04/2026` is read month-first; prefer ISO dates.

**Olist dataset:** Olist ships as separate tables. Join `orders` + `order_items` + `customers` + `products` + `order_payments` into the sales contract above (`order_status→status`, `order_purchase_timestamp→order_date`, `customer_unique_id→customer_id`, `product_category_name→category`, `customer_state→region`, `price→unit_price`). Because the business key is `order_id|product_id`, aggregate repeated products within an order into one row with `quantity = count`. Olist is historical (2016–2018), so split the joined table by date to simulate daily arrivals.

## Design decisions (the parts worth discussing in an interview)

1. **Staging → fact with a quality gate.** Cleaned rows land in `stg_*`; SQL checks run on staging inside the same transaction as the merge. A failed `error` check rolls the whole load back, so the warehouse never holds half-validated data. `warn` checks (missing category, cancellation spike, price outliers) are recorded and surfaced in the report.
2. **Never silently drop data.** Every rejected row is written to `data/rejected/` with the rule it broke. Exact duplicates are counted (`rows_deduped`), and the last record wins.
3. **Idempotent by design.** Files are fingerprinted (SHA-256) and skipped if already loaded successfully. Loads are upserts on a business key (`order_id|product_id`, `expense_id`), so corrected data re-sent later replaces the old rows instead of duplicating them.
4. **Portable SQL.** Schema, views and checks use no dialect-specific features, so the same files run on SQLite and PostgreSQL. Dates are stored as `DATE`, month and week buckets are precomputed as text.
5. **Dashboard layer = views at daily grain.** `vw_*_daily` views are additive, so a BI tool can re-aggregate to any range without double counting.
6. **Observability.** `etl_run_log` (rows read/rejected/deduped/loaded per file) and `dq_check_results` give a full audit trail; the process exits non-zero when any file fails.
7. **Config-driven extension.** A new feed = one cleaner + one DDL block + one check list + one `DatasetSpec` in `pipeline/datasets.py`.

## KPI definitions

| KPI | Definition |
|---|---|
| Revenue | Sum of `net_revenue` (`quantity × unit_price × (1 − discount)`) for lines with `status = completed` |
| Completed orders | Distinct `order_id` with status completed |
| Average order value | Revenue ÷ completed orders |
| Cancellation / return rate | Cancelled (returned) orders ÷ all orders in the period |
| Revenue minus expenses | Revenue − sum of `fact_expenses.amount` in the same period (a simple operating view, not accounting profit) |

Views: `vw_daily_kpis`, `vw_sales_by_category_daily`, `vw_sales_by_region_daily`, `vw_sales_by_product_daily`, `vw_monthly_pnl`, `vw_customer_summary`.

## PostgreSQL

```bash
pip install psycopg2-binary
docker compose up -d
export DATABASE_URL=postgresql+psycopg2://pipeline:pipeline@localhost:5432/sales_dw
python -m pipeline.run
```

For large volumes, convert the `vw_*` views to `MATERIALIZED VIEW` and `REFRESH MATERIALIZED VIEW` at the end of a run. Connect Metabase, Power BI or Superset directly to the `vw_*` views.

## Scheduling

* **cron:** `orchestration/crontab.example` (daily ingest at 06:00, weekly report on Mondays).
* **Airflow:** `orchestration/dag_sales_pipeline.py`. The DAG only schedules and retries; the logic stays in the CLI.

CLI flags: `--input <folder>`, `--report daily|weekly|none`, `--as-of YYYY-MM-DD` (default: latest sales date in the warehouse), `--skip-ingest`.

## Tests

```bash
python -m unittest discover -s tests -t . -v
```

* `test_cleaning.py`: every validation rule, dedupe, standardisation, revenue maths.
* `test_sql_layer.py`: schema, DQ checks, upsert idempotency and KPI view numbers, using stdlib `sqlite3`.
* `test_report_render.py`: report rendering, including empty previous period and freshness warnings.
* `test_pipeline_integration.py`: full end-to-end run on a temp SQLite DB (needs SQLAlchemy).

## Project layout

```
pipeline/   config · cleaning · quality · datasets · load · report · run (CLI)
sql/        01_schema.sql · 02_views.sql
scripts/    generate_sample_data.py
orchestration/  crontab.example · dag_sales_pipeline.py
tests/      unit + SQL + integration tests
```

## Known limitations and next steps

* The status of an order is tracked per line; an order whose lines have mixed statuses is counted in each.
* Single-currency assumption (`REPORT_CURRENCY` is only a display symbol).
* Next: a Streamlit or Metabase dashboard on the views, Slack/email alerts on failure, freshness SLAs per feed, and an Olist adapter script.
