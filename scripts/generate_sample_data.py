"""Generate realistic, deliberately messy sample CSVs so the pipeline can be demoed end to end.

    python scripts/generate_sample_data.py --days 21
Creates sales_<date>.csv (one per day) and expenses_<date>.csv in data/incoming/.
About 4% of sales rows are dirty on purpose: duplicates, bad dates, negative quantities,
unknown statuses, missing ids, inconsistent casing and whitespace.
"""
from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

CATALOG = {
    "Electronics": [("P-E%02d" % i, p) for i, p in enumerate([1499, 2999, 799, 12999, 499, 1999], 1)],
    "Home & Kitchen": [("P-H%02d" % i, p) for i, p in enumerate([599, 1299, 349, 2499, 899], 1)],
    "Fashion": [("P-F%02d" % i, p) for i, p in enumerate([799, 1599, 499, 2199, 999, 399], 1)],
    "Beauty": [("P-B%02d" % i, p) for i, p in enumerate([299, 649, 199, 1199], 1)],
    "Sports": [("P-S%02d" % i, p) for i, p in enumerate([1799, 949, 2599, 549], 1)],
    "Books": [("P-K%02d" % i, p) for i, p in enumerate([299, 399, 249, 499], 1)],
}
REGIONS = ["Maharashtra", "Karnataka", "Delhi", "Tamil Nadu", "Gujarat", "West Bengal"]
PAYMENTS = ["upi", "card", "cod", "netbanking"]
EXPENSE_CATS = {"Marketing": ["Google Ads", "Meta Ads"], "Logistics": ["Delhivery", "Blue Dart"],
                "Salaries": ["Payroll"], "Software": ["AWS", "Zoho"], "Packaging": ["PackCo"]}
SALES_HEADER = ["order_id", "order_date", "customer_id", "product_id", "category", "region",
                "payment_type", "status", "quantity", "unit_price", "discount"]


def make_sales(day: date, rng: random.Random, customers: list[str]) -> list[list]:
    products = [(pid, cat, price) for cat, items in CATALOG.items() for pid, price in items]
    weekend_boost = 1.3 if day.weekday() >= 5 else 1.0
    rows = []
    for n in range(int(rng.randint(45, 80) * weekend_boost)):
        order_id = f"ORD-{day:%Y%m%d}-{n:04d}"
        customer, region = rng.choice(customers), rng.choice(REGIONS)
        status = rng.choices(["completed", "cancelled", "returned"], [86, 8, 6])[0]
        pay = rng.choice(PAYMENTS)
        for pid, cat, price in rng.sample(products, rng.choice([1, 1, 1, 2, 3])):
            rows.append([order_id, day.isoformat(), customer, pid, cat, region, pay, status,
                         rng.choice([1, 1, 1, 2, 3]), price,
                         rng.choice([0, 0, 0, 0.05, 0.1, 0.15])])
    # --- inject dirt -------------------------------------------------------------
    for _ in range(max(2, len(rows) // 25)):
        i = rng.randrange(len(rows))
        row = list(rows[i])
        kind = rng.choice(["dup", "date", "qty", "status", "cust", "case", "price", "fmt", "cat"])
        if kind == "dup":
            rows.append(row)
        elif kind == "date":
            row[1] = "not-a-date"
        elif kind == "qty":
            row[8] = rng.choice([-1, 0, "two"])
        elif kind == "status":
            row[7] = "lost-in-transit"
        elif kind == "cust":
            row[2] = ""
        elif kind == "case":
            row[4], row[5], row[7] = f"  {row[4].upper()} ", row[5].lower(), "Delivered"
        elif kind == "price":
            row[9] = "abc"
        elif kind == "fmt":
            row[1] = day.strftime("%d %b %Y")
        elif kind == "cat":
            row[4] = ""
        if kind != "dup":
            rows[i] = row
    rng.shuffle(rows)
    return rows


def make_expenses(day: date, rng: random.Random) -> list[list]:
    rows = []
    for n, (cat, vendors) in enumerate(EXPENSE_CATS.items()):
        if cat == "Salaries" and day.day != 1:
            continue
        amount = rng.randint(150000, 250000) if cat == "Salaries" else rng.randint(2000, 25000)
        rows.append([f"EXP-{day:%Y%m%d}-{n:02d}", day.isoformat(), cat, rng.choice(vendors), amount])
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "incoming")
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    customers = [f"C{i:05d}" for i in range(1, 401)]
    args.out.mkdir(parents=True, exist_ok=True)
    for offset in range(args.days - 1, -1, -1):
        day = args.end - timedelta(days=offset)
        for name, header, rows in (
            (f"sales_{day:%Y-%m-%d}.csv", SALES_HEADER, make_sales(day, rng, customers)),
            (f"expenses_{day:%Y-%m-%d}.csv", ["expense_id", "expense_date", "category", "vendor", "amount"],
             make_expenses(day, rng)),
        ):
            if not rows:
                continue
            with (args.out / name).open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(header)
                w.writerows(rows)
    print(f"Wrote sample files for {args.days} days to {args.out}")


if __name__ == "__main__":
    main()
