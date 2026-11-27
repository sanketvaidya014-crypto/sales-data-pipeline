"""Daily / weekly report + CSV exports of the KPI views.

`fetch_report_data` talks to the database; `render_markdown` is pure so it is easy to test.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from typing import TYPE_CHECKING

from . import config

if TYPE_CHECKING:                      # SQLAlchemy is only needed when actually querying
    from sqlalchemy.engine import Engine


@dataclass
class ReportData:
    period: str
    cur_start: date
    cur_end: date
    prev_start: date
    prev_end: date
    cur_daily: pd.DataFrame
    prev_daily: pd.DataFrame
    categories: pd.DataFrame
    regions: pd.DataFrame
    products: pd.DataFrame
    expenses_cur: float
    expenses_prev: float
    latest_sales_date: date
    recent_runs: pd.DataFrame
    dq_failures: pd.DataFrame


# ------------------------------------------------------------------ fetching
def _read(conn, sql: str, **params) -> pd.DataFrame:
    from sqlalchemy import text
    return pd.read_sql(text(sql), conn, params=params)


def _numeric(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    for c in cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c])
    return df


def fetch_report_data(engine: Engine, period: str, as_of: date | None = None) -> ReportData | None:
    from sqlalchemy import text
    days = 1 if period == "daily" else 7
    with engine.connect() as conn:
        latest = conn.execute(text("SELECT MAX(order_date) FROM fact_sales")).scalar()
        if latest is None:
            return None
        latest = pd.to_datetime(latest).date()
        end = as_of or latest
        start = end - timedelta(days=days - 1)
        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=days - 1)

        def window(view: str, s: date, e: date, extra: str = "") -> pd.DataFrame:
            return _read(conn, f"SELECT * FROM {view} WHERE order_date BETWEEN :s AND :e {extra}",
                         s=s.isoformat(), e=e.isoformat())

        def dim(view: str, col: str) -> pd.DataFrame:
            df = _read(
                conn,
                f"SELECT {col}, SUM(revenue) AS revenue, SUM(units) AS units FROM {view} "
                f"WHERE order_date BETWEEN :s AND :e GROUP BY {col} ORDER BY revenue DESC",
                s=start.isoformat(), e=end.isoformat())
            return _numeric(df, ["revenue", "units"])

        cur = _numeric(window("vw_daily_kpis", start, end, "ORDER BY order_date"),
                       ["total_orders", "completed_orders", "cancelled_orders",
                        "returned_orders", "units", "revenue"])
        prev = _numeric(window("vw_daily_kpis", prev_start, prev_end),
                        ["total_orders", "completed_orders", "cancelled_orders",
                         "returned_orders", "units", "revenue"])

        products = _read(
            conn,
            "SELECT product_id, category, SUM(revenue) AS revenue, SUM(units) AS units "
            "FROM vw_sales_by_product_daily WHERE order_date BETWEEN :s AND :e "
            "GROUP BY product_id, category ORDER BY revenue DESC",
            s=start.isoformat(), e=end.isoformat())
        products = _numeric(products, ["revenue", "units"])

        def expenses(s: date, e: date) -> float:
            v = conn.execute(
                text("SELECT COALESCE(SUM(amount), 0) FROM fact_expenses "
                     "WHERE expense_date BETWEEN :s AND :e"),
                {"s": s.isoformat(), "e": e.isoformat()}).scalar()
            return float(v or 0)

        runs = _read(conn, "SELECT file_name, dataset, status, rows_read, rows_rejected, "
                           "rows_deduped, rows_loaded FROM etl_run_log "
                           "ORDER BY finished_at DESC LIMIT 10")
        dq = _read(conn, "SELECT dataset, check_name, severity, violations FROM dq_check_results "
                         "WHERE passed = 0 ORDER BY checked_at DESC LIMIT 10")

        return ReportData(
            period=period, cur_start=start, cur_end=end, prev_start=prev_start,
            prev_end=prev_end, cur_daily=cur, prev_daily=prev,
            categories=dim("vw_sales_by_category_daily", "category"),
            regions=dim("vw_sales_by_region_daily", "region"),
            products=products, expenses_cur=expenses(start, end),
            expenses_prev=expenses(prev_start, prev_end),
            latest_sales_date=latest, recent_runs=runs, dq_failures=dq,
        )


# ----------------------------------------------------------------- rendering
def headline(daily: pd.DataFrame) -> dict[str, float]:
    revenue = float(daily["revenue"].sum()) if len(daily) else 0.0
    orders = int(daily["completed_orders"].sum()) if len(daily) else 0
    total = int(daily["total_orders"].sum()) if len(daily) else 0
    cancelled = int(daily["cancelled_orders"].sum()) if len(daily) else 0
    returned = int(daily["returned_orders"].sum()) if len(daily) else 0
    return {
        "revenue": revenue,
        "orders": orders,
        "units": int(daily["units"].sum()) if len(daily) else 0,
        "aov": revenue / orders if orders else 0.0,
        "cancel_rate": cancelled / total if total else 0.0,
        "return_rate": returned / total if total else 0.0,
    }


def _pct_change(cur: float, prev: float) -> str:
    return "n/a" if not prev else f"{(cur - prev) / prev * 100:+.1f}%"


def _pp_change(cur: float, prev: float) -> str:
    return f"{(cur - prev) * 100:+.1f} pp"


def _md_table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _top_table(df: pd.DataFrame, label: str, n: int, cur: str) -> str:
    if df.empty:
        return "_No sales in this period._"
    total = df["revenue"].sum()
    rows = [[r[label], f"{cur}{r['revenue']:,.0f}", f"{int(r['units']):,}",
             f"{r['revenue'] / total * 100:.1f}%" if total else "n/a"]
            for r in df.head(n).to_dict("records")]
    title = {"product_id": "Product"}.get(label, label.title())
    return _md_table([title, "Revenue", "Units", "Share"], rows)


def render_markdown(d: ReportData, currency: str = "", generated_at: datetime | None = None,
                    today: date | None = None) -> str:
    cur_h, prev_h = headline(d.cur_daily), headline(d.prev_daily)
    today = today or date.today()
    generated_at = generated_at or datetime.now()
    window = (d.cur_start.isoformat() if d.period == "daily"
              else f"{d.cur_start.isoformat()} to {d.cur_end.isoformat()}")
    prev_label = "vs previous day" if d.period == "daily" else "vs previous 7 days"
    behind = (today - d.latest_sales_date).days

    L: list[str] = [f"# {d.period.title()} Sales Report: {window}", "",
                    f"_Generated {generated_at:%Y-%m-%d %H:%M}. Revenue counts completed orders only, "
                    f"net of discounts._", ""]
    if behind > 1:
        L += [f"> **Data freshness warning:** the latest sales date in the warehouse is "
              f"{d.latest_sales_date.isoformat()} ({behind} days behind today).", ""]

    profit_cur = cur_h["revenue"] - d.expenses_cur
    profit_prev = prev_h["revenue"] - d.expenses_prev
    L += ["## Headline KPIs", "", _md_table(
        ["KPI", "Value", prev_label.capitalize()],
        [["Revenue", f"{currency}{cur_h['revenue']:,.2f}", _pct_change(cur_h["revenue"], prev_h["revenue"])],
         ["Completed orders", f"{cur_h['orders']:,}", _pct_change(cur_h["orders"], prev_h["orders"])],
         ["Units sold", f"{cur_h['units']:,}", _pct_change(cur_h["units"], prev_h["units"])],
         ["Average order value", f"{currency}{cur_h['aov']:,.2f}", _pct_change(cur_h["aov"], prev_h["aov"])],
         ["Cancellation rate", f"{cur_h['cancel_rate'] * 100:.1f}%", _pp_change(cur_h["cancel_rate"], prev_h["cancel_rate"])],
         ["Return rate", f"{cur_h['return_rate'] * 100:.1f}%", _pp_change(cur_h["return_rate"], prev_h["return_rate"])],
         ["Expenses", f"{currency}{d.expenses_cur:,.2f}", _pct_change(d.expenses_cur, d.expenses_prev)],
         ["Revenue minus expenses", f"{currency}{profit_cur:,.2f}", _pct_change(profit_cur, profit_prev)]]), ""]

    if d.period == "weekly" and len(d.cur_daily):
        L += ["## Daily revenue", "", _md_table(
            ["Date", "Orders", "Revenue"],
            [[str(r.order_date)[:10], f"{int(r.completed_orders):,}", f"{currency}{r.revenue:,.0f}"]
             for r in d.cur_daily.itertuples(index=False)]), ""]

    L += ["## Top categories", "", _top_table(d.categories, "category", 5, currency), "",
          "## Regions", "", _top_table(d.regions, "region", 10, currency), "",
          "## Top 5 products", "", _top_table(d.products, "product_id", 5, currency), ""]

    L += ["## Pipeline health", ""]
    if d.recent_runs.empty:
        L += ["_No runs logged yet._", ""]
    else:
        L += [_md_table(["File", "Dataset", "Status", "Read", "Rejected", "Deduped", "Loaded"],
                        [[r.file_name, r.dataset, r.status] +
                         ["" if pd.isna(x) else int(x) for x in (r.rows_read, r.rows_rejected,
                                                                 r.rows_deduped, r.rows_loaded)]
                         for r in d.recent_runs.itertuples(index=False)]), ""]
    if d.dq_failures.empty:
        L += ["All recorded data-quality checks passed.", ""]
    else:
        L += ["**Data-quality checks that flagged rows (latest 10):**", "", _md_table(
            ["Dataset", "Check", "Severity", "Rows"],
            [[r.dataset, r.check_name, r.severity, int(r.violations)]
             for r in d.dq_failures.itertuples(index=False)]), ""]
    return "\n".join(L)


# ------------------------------------------------------------------- output
def build_report(engine: Engine, period: str, as_of: date | None = None,
                 out_dir: Path | None = None) -> Path | None:
    data = fetch_report_data(engine, period, as_of)
    if data is None:
        return None
    out_dir = out_dir or config.REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{period}_{data.cur_end.isoformat()}.md"
    path.write_text(render_markdown(data, config.CURRENCY), encoding="utf-8")
    return path


def export_views(engine: Engine, out_dir: Path | None = None) -> list[Path]:
    """Write each KPI view to CSV: a zero-setup source for Power BI / Excel / Looker Studio."""
    out_dir = out_dir or config.EXPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    with engine.connect() as conn:
        for view in config.KPI_VIEWS:
            p = out_dir / f"{view}.csv"
            _read(conn, f"SELECT * FROM {view}").to_csv(p, index=False)
            paths.append(p)
    return paths
