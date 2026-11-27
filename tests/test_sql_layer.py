"""Tests the SQL itself (schema, DQ checks, upsert pattern, KPI views) using stdlib sqlite3,
so no SQLAlchemy is needed. The same SQL is what runs on PostgreSQL."""
import sqlite3
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from pipeline.cleaning import SALES_COLUMNS, EXPENSE_COLUMNS, clean_expenses, clean_sales
from pipeline.quality import EXPENSE_CHECKS, SALES_CHECKS

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
HEADER = ["order_id", "order_date", "customer_id", "product_id", "category", "region",
          "payment_type", "status", "quantity", "unit_price", "discount"]


def statements(text):
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def insert(con, table, df, columns):
    df = df.astype(object).copy()
    for c in df.columns:
        df[c] = df[c].map(lambda v: v.isoformat() if isinstance(v, date) else v)
    ph = ", ".join(f":{c}" for c in columns)
    con.executemany(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({ph})",
                    df[columns].to_dict("records"))


def sales_frame():
    rows = [
        ["O1", "2026-03-02", "C1", "P1", "Books", "Delhi", "upi", "completed", "2", "100", "0.1"],
        ["O1", "2026-03-02", "C1", "P2", "Books", "Delhi", "upi", "completed", "1", "50", "0"],
        ["O2", "2026-03-02", "C2", "P1", "Books", "Goa", "cod", "cancelled", "1", "100", "0"],
        ["O3", "2026-03-03", "C1", "P3", "Toys", "Delhi", "card", "completed", "3", "10", "0"],
        ["O4", "2026-03-03", "C3", "P3", "Toys", "Goa", "card", "returned", "1", "10", "0"],
        ["O5", "2026-04-01", "C2", "P1", "Books", "Goa", "upi", "completed", "1", "100", "0.5"],
    ]
    return pd.DataFrame(rows, columns=HEADER, dtype=str)


class SqlLayerTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        for f in sorted(SQL_DIR.glob("*.sql")):
            for s in statements(f.read_text(encoding="utf-8")):
                self.con.execute(s)
        self.sales = clean_sales(sales_frame()).clean

    def q(self, sql, **p):
        return self.con.execute(sql, p).fetchall()

    def merge(self, stg, fact, key, cols, df):
        self.con.execute(f"DELETE FROM {stg}")
        insert(self.con, stg, df, cols)
        self.con.execute(f"DELETE FROM {fact} WHERE {key} IN (SELECT {key} FROM {stg})")
        self.con.execute(f"INSERT INTO {fact} ({', '.join(cols)}) SELECT {', '.join(cols)} FROM {stg}")

    def test_clean_data_passes_all_checks(self):
        insert(self.con, "stg_sales", self.sales, SALES_COLUMNS)
        for c in SALES_CHECKS:
            self.assertEqual(self.q(c.sql.format(t="stg_sales"))[0][0], 0, c.name)

    def test_checks_catch_bad_staging_data(self):
        self.con.execute("DELETE FROM stg_sales")
        self.assertEqual(self.q(SALES_CHECKS[0].sql.format(t="stg_sales"))[0][0], 1)  # empty
        insert(self.con, "stg_sales", self.sales, SALES_COLUMNS)
        self.con.execute("UPDATE stg_sales SET net_revenue = -5 WHERE sale_key = 'O1|P1'")
        self.con.execute("UPDATE stg_sales SET order_date = '2999-01-01' WHERE sale_key = 'O3|P3'")
        by = {c.name: self.q(c.sql.format(t="stg_sales"))[0][0] for c in SALES_CHECKS}
        self.assertEqual(by["negative_revenue"], 1)
        self.assertEqual(by["future_order_dates"], 1)

    def test_upsert_is_idempotent_and_updates(self):
        self.merge("stg_sales", "fact_sales", "sale_key", SALES_COLUMNS, self.sales)
        self.merge("stg_sales", "fact_sales", "sale_key", SALES_COLUMNS, self.sales)
        self.assertEqual(self.q("SELECT COUNT(*) FROM fact_sales")[0][0], 6)
        changed = self.sales.copy()
        changed.loc[changed.sale_key == "O3|P3", "status"] = "returned"
        self.merge("stg_sales", "fact_sales", "sale_key", SALES_COLUMNS, changed)
        self.assertEqual(self.q("SELECT COUNT(*) FROM fact_sales")[0][0], 6)
        self.assertEqual(self.q("SELECT status FROM fact_sales WHERE sale_key='O3|P3'")[0][0], "returned")

    def test_kpi_views(self):
        self.merge("stg_sales", "fact_sales", "sale_key", SALES_COLUMNS, self.sales)
        daily = {r[0]: r for r in self.q(
            "SELECT order_date, total_orders, completed_orders, cancelled_orders, returned_orders, "
            "unique_customers, units, revenue, avg_order_value FROM vw_daily_kpis")}
        # 2026-03-02: O1 completed (2*100*0.9 + 50 = 230), O2 cancelled
        self.assertEqual(daily["2026-03-02"][1:], (2, 1, 1, 0, 1, 3, 230.0, 230.0))
        # 2026-03-03: O3 completed (30), O4 returned
        self.assertEqual(daily["2026-03-03"][1:], (2, 1, 0, 1, 1, 3, 30.0, 30.0))
        cat = dict(self.q("SELECT category, SUM(revenue) FROM vw_sales_by_category_daily GROUP BY category"))
        self.assertEqual(cat, {"Books": 280.0, "Toys": 30.0})
        cust = {r[0]: r[1:] for r in self.q(
            "SELECT customer_id, orders, lifetime_revenue, is_repeat_customer FROM vw_customer_summary")}
        self.assertEqual(cust["C1"], (2, 260.0, 1))
        self.assertNotIn("C3", cust)    # only a returned order -> no completed purchases

    def test_monthly_pnl_includes_months_with_only_expenses(self):
        self.merge("stg_sales", "fact_sales", "sale_key", SALES_COLUMNS, self.sales)
        exp = clean_expenses(pd.DataFrame(
            [["E1", "2026-03-10", "Marketing", "Ads", "100"],
             ["E2", "2026-05-10", "Software", "AWS", "40"]],
            columns=["expense_id", "expense_date", "category", "vendor", "amount"], dtype=str)).clean
        self.merge("stg_expenses", "fact_expenses", "expense_id", EXPENSE_COLUMNS, exp)
        for c in EXPENSE_CHECKS:
            self.assertEqual(self.q(c.sql.format(t="stg_expenses"))[0][0], 0, c.name)
        pnl = {r[0]: r[1:] for r in self.q("SELECT month, revenue, expenses, profit, margin_pct FROM vw_monthly_pnl")}
        self.assertEqual(pnl["2026-03"], (260.0, 100.0, 160.0, round(160 / 260 * 100, 2)))
        self.assertEqual(pnl["2026-05"], (0, 40.0, -40.0, None))   # expenses-only month, no divide-by-zero


if __name__ == "__main__":
    unittest.main()
