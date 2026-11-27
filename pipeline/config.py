"""Central configuration. Everything can be overridden with environment variables."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))

INCOMING_DIR = DATA_DIR / "incoming"    # drop new CSV files here
PROCESSED_DIR = DATA_DIR / "processed"  # successfully loaded files are archived here
FAILED_DIR = DATA_DIR / "failed"        # files that could not be loaded
REJECTED_DIR = DATA_DIR / "rejected"    # row-level rejects, with the reason
REPORTS_DIR = DATA_DIR / "reports"      # daily / weekly markdown reports
EXPORTS_DIR = DATA_DIR / "exports"      # CSV snapshots of KPI views (for Power BI / Excel)
LOG_DIR = ROOT / "logs"
SQL_DIR = ROOT / "sql"

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'warehouse.db'}")
CURRENCY = os.getenv("REPORT_CURRENCY", "₹")

# Views exported as CSV after every run (the dashboard layer).
KPI_VIEWS = [
    "vw_daily_kpis",
    "vw_sales_by_category_daily",
    "vw_sales_by_region_daily",
    "vw_sales_by_product_daily",
    "vw_monthly_pnl",
    "vw_customer_summary",
]


def ensure_dirs() -> None:
    for d in (DATA_DIR, INCOMING_DIR, PROCESSED_DIR, FAILED_DIR,
              REJECTED_DIR, REPORTS_DIR, EXPORTS_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
