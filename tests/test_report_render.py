import unittest
from datetime import date, datetime

import pandas as pd

from pipeline.report import ReportData, headline, render_markdown

COLS = ["order_date", "total_orders", "completed_orders", "cancelled_orders",
        "returned_orders", "units", "revenue"]


def data(period="weekly", prev_rows=None):
    cur = pd.DataFrame([["2026-11-20", 10, 8, 1, 1, 14, 8000.0],
                        ["2026-11-21", 12, 10, 1, 1, 18, 12000.0]], columns=COLS)
    prev = pd.DataFrame(prev_rows or [], columns=COLS)
    dim = lambda label: pd.DataFrame([[label + "A", 15000.0, 25], [label + "B", 5000.0, 7]],
                                     columns=[label, "revenue", "units"])
    return ReportData(
        period=period, cur_start=date(2026, 11, 20), cur_end=date(2026, 11, 21),
        prev_start=date(2026, 11, 18), prev_end=date(2026, 11, 19),
        cur_daily=cur, prev_daily=prev, categories=dim("category"), regions=dim("region"),
        products=dim("product_id"), expenses_cur=5000.0, expenses_prev=0.0,
        latest_sales_date=date(2026, 11, 21),
        recent_runs=pd.DataFrame([["sales_x.csv", "sales", "success", 100, 4, 1, 95]],
                                 columns=["file_name", "dataset", "status", "rows_read",
                                          "rows_rejected", "rows_deduped", "rows_loaded"]),
        dq_failures=pd.DataFrame([["sales", "unknown_category", "warn", 3]],
                                 columns=["dataset", "check_name", "severity", "violations"]),
    )


class RenderTests(unittest.TestCase):
    def test_headline(self):
        h = headline(data().cur_daily)
        self.assertEqual((h["revenue"], h["orders"], h["units"]), (20000.0, 18, 32))
        self.assertAlmostEqual(h["aov"], 20000 / 18)
        self.assertAlmostEqual(h["cancel_rate"], 2 / 22)

    def test_empty_previous_period_does_not_crash(self):
        md = render_markdown(data(), "₹", datetime(2026, 11, 22, 6), today=date(2026, 11, 22))
        self.assertIn("# Weekly Sales Report: 2026-11-20 to 2026-11-21", md)
        self.assertIn("n/a", md)                       # no previous period to compare with
        self.assertIn("₹20,000.00", md)
        self.assertIn("## Daily revenue", md)
        self.assertIn("unknown_category", md)
        self.assertNotIn("freshness warning", md)

    def test_freshness_warning_and_daily_layout(self):
        md = render_markdown(data("daily"), "", datetime(2026, 11, 28), today=date(2026, 11, 27))
        self.assertIn("freshness warning", md)
        self.assertIn("# Daily Sales Report: 2026-11-20", md)
        self.assertNotIn("## Daily revenue", md)

    def test_no_sales_in_window(self):
        d = data()
        d.cur_daily = d.cur_daily.iloc[0:0]
        d.categories = d.categories.iloc[0:0]
        md = render_markdown(d, "", today=date(2026, 11, 22))
        self.assertIn("No sales in this period", md)


if __name__ == "__main__":
    unittest.main()
