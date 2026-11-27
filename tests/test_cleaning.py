import unittest
from datetime import date, timedelta

import pandas as pd

from pipeline.cleaning import SchemaError, clean_expenses, clean_sales

HEADER = ["order_id", "order_date", "customer_id", "product_id", "category", "region",
          "payment_type", "status", "quantity", "unit_price", "discount"]


def frame(*rows):
    return pd.DataFrame(list(rows), columns=HEADER, dtype=str)


GOOD = ["O1", "2026-03-02", "C1", "P1", "electronics", " maharashtra ", "UPI", "Delivered", "2", "100", "0.1"]


class SalesCleaningTests(unittest.TestCase):
    def test_happy_path_and_standardisation(self):
        r = clean_sales(frame(GOOD))
        row = r.clean.iloc[0]
        self.assertEqual((r.rows_read, r.rows_rejected, r.rows_deduped), (1, 0, 0))
        self.assertEqual(row.category, "Electronics")
        self.assertEqual(row.region, "Maharashtra")
        self.assertEqual(row.payment_type, "upi")
        self.assertEqual(row.status, "completed")          # 'Delivered' alias
        self.assertEqual(row.sale_key, "O1|P1")
        self.assertEqual(row.gross_revenue, 200.0)
        self.assertEqual(row.net_revenue, 180.0)
        self.assertEqual(row.order_month, "2026-03")
        self.assertEqual(row.order_week, "2026-03-02")      # a Monday
        self.assertEqual(row.order_date, date(2026, 3, 2))

    def test_rejects_carry_reasons(self):
        bad = [
            GOOD[:1] + ["not-a-date"] + GOOD[2:],
            GOOD[:8] + ["-1"] + GOOD[9:],
            GOOD[:9] + ["abc"] + GOOD[10:],
            GOOD[:7] + ["lost"] + GOOD[8:],
            GOOD[:2] + [""] + GOOD[3:],
            GOOD[:10] + ["1.5"],
            GOOD[:1] + [(date.today() + timedelta(days=3)).isoformat()] + GOOD[2:],
        ]
        r = clean_sales(frame(GOOD, *bad))
        self.assertEqual(len(r.clean), 1)
        self.assertEqual(r.rows_rejected, 7)
        reasons = " | ".join(r.rejected["reject_reason"])
        for expected in ("invalid order_date", "invalid quantity", "invalid unit_price",
                         "unknown status", "missing customer_id", "invalid discount",
                         "in the future"):
            self.assertIn(expected, reasons)

    def test_duplicates_last_wins(self):
        first = GOOD[:8] + ["1"] + GOOD[9:]
        r = clean_sales(frame(first, GOOD))
        self.assertEqual(len(r.clean), 1)
        self.assertEqual(r.rows_deduped, 1)
        self.assertEqual(int(r.clean.iloc[0].quantity), 2)

    def test_blank_discount_is_zero_and_missing_category_unknown(self):
        row = GOOD[:4] + [""] + GOOD[5:10] + [""]
        r = clean_sales(frame(row))
        self.assertEqual(r.rows_rejected, 0)
        self.assertEqual(r.clean.iloc[0].discount, 0.0)
        self.assertEqual(r.clean.iloc[0].category, "Unknown")

    def test_mixed_date_formats(self):
        r = clean_sales(frame(GOOD, GOOD[:1] + ["02 Mar 2026"] + GOOD[2:3] + ["P2"] + GOOD[4:]))
        self.assertEqual(len(r.clean), 2)

    def test_missing_column_raises(self):
        with self.assertRaises(SchemaError):
            clean_sales(pd.DataFrame({"order_id": ["1"]}))

    def test_column_names_are_normalised(self):
        df = frame(GOOD)
        df.columns = [c.upper() for c in df.columns]
        self.assertEqual(len(clean_sales(df).clean), 1)


class ExpenseCleaningTests(unittest.TestCase):
    def test_expenses(self):
        raw = pd.DataFrame(
            [["E1", "2026-03-01", "marketing", " google ads ", "1500.456"],
             ["E2", "2026-03-01", "", "x", "-5"],
             ["E1", "2026-03-01", "marketing", "google ads", "1600"]],
            columns=["expense_id", "expense_date", "category", "vendor", "amount"], dtype=str)
        r = clean_expenses(raw)
        self.assertEqual(r.rows_rejected, 1)
        self.assertEqual(r.rows_deduped, 1)
        self.assertEqual(r.clean.iloc[0].amount, 1600.0)
        self.assertEqual(r.clean.iloc[0].vendor, "Google Ads")
        self.assertEqual(r.clean.iloc[0].expense_month, "2026-03")


if __name__ == "__main__":
    unittest.main()
