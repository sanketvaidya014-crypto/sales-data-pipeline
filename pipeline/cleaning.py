"""Validation, cleaning and de-duplication (pure pandas, no database access).

Design: bad rows are never silently dropped. Every rule that fails adds a reason to the
row; rejected rows are returned (with reasons) so they can be written to data/rejected/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

SALES_REQUIRED = [
    "order_id", "order_date", "customer_id", "product_id", "category",
    "region", "payment_type", "status", "quantity", "unit_price",
]
SALES_COLUMNS = [
    "sale_key", "order_id", "order_date", "customer_id", "product_id", "category",
    "region", "payment_type", "status", "quantity", "unit_price", "discount",
    "gross_revenue", "net_revenue", "order_month", "order_week",
]
EXPENSE_REQUIRED = ["expense_id", "expense_date", "category", "vendor", "amount"]
EXPENSE_COLUMNS = [
    "expense_id", "expense_date", "category", "vendor", "amount", "expense_month",
]

VALID_STATUS = {"completed", "cancelled", "returned"}
STATUS_ALIASES = {
    "delivered": "completed", "complete": "completed", "paid": "completed",
    "canceled": "cancelled", "cancel": "cancelled",
    "refunded": "returned", "return": "returned",
}


class SchemaError(ValueError):
    """The file does not have the columns the data contract requires."""


@dataclass
class CleanResult:
    clean: pd.DataFrame
    rejected: pd.DataFrame
    rows_read: int
    rows_rejected: int
    rows_deduped: int
    reject_reasons: dict[str, int] = field(default_factory=dict)


# ----------------------------------------------------------------- helpers
def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    return df


def _require(df: pd.DataFrame, required: list[str]) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SchemaError(f"Missing required column(s): {', '.join(missing)}")


def _strip(series: pd.Series) -> pd.Series:
    """Trim whitespace and turn blanks into missing values."""
    s = series.astype("object").where(series.notna(), None)
    s = s.map(lambda v: v.strip() if isinstance(v, str) else v)
    return s.map(lambda v: None if v in ("", "nan", "NaN", "None", "null", "NULL") else v)


class _Reasons:
    """Collects per-row rejection reasons."""

    def __init__(self, index: pd.Index) -> None:
        self.values = pd.Series("", index=index, dtype="object")

    def flag(self, mask: pd.Series, message: str) -> None:
        mask = mask.fillna(False).astype(bool)
        current = self.values.loc[mask]
        self.values.loc[mask] = current.map(lambda r: f"{r}; {message}" if r else message)

    @property
    def rejected_mask(self) -> pd.Series:
        return self.values != ""


def _summarise_reasons(reasons: pd.Series) -> dict[str, int]:
    counts: dict[str, int] = {}
    for text in reasons[reasons != ""]:
        for r in text.split("; "):
            counts[r] = counts.get(r, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def _parse_dates(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce", format="mixed").dt.normalize()


def _today() -> pd.Timestamp:
    return pd.Timestamp(date.today())


# ------------------------------------------------------------------- sales
def clean_sales(raw: pd.DataFrame) -> CleanResult:
    df = _normalise_columns(raw)
    _require(df, SALES_REQUIRED)
    rows_read = len(df)
    if "discount" not in df.columns:
        df["discount"] = "0"

    text_cols = ["order_id", "customer_id", "product_id", "category", "region",
                 "payment_type", "status"]
    for c in text_cols:
        df[c] = _strip(df[c])

    reasons = _Reasons(df.index)
    for c in ("order_id", "customer_id", "product_id"):
        reasons.flag(df[c].isna(), f"missing {c}")

    order_date = _parse_dates(df["order_date"])
    reasons.flag(order_date.isna(), "invalid order_date")
    reasons.flag(order_date > _today(), "order_date in the future")

    qty = pd.to_numeric(df["quantity"], errors="coerce")
    reasons.flag(qty.isna() | (qty <= 0) | (qty % 1 != 0), "invalid quantity")

    price = pd.to_numeric(df["unit_price"], errors="coerce")
    reasons.flag(price.isna() | (price < 0), "invalid unit_price")

    discount_raw = _strip(df["discount"])
    blank_discount = discount_raw.isna()                 # a blank discount simply means 0
    discount = pd.to_numeric(discount_raw, errors="coerce")
    reasons.flag(discount.isna() & ~blank_discount, "invalid discount (expect 0-1)")
    discount = discount.fillna(0.0)
    reasons.flag((discount < 0) | (discount > 1), "invalid discount (expect 0-1)")

    status = df["status"].str.lower().replace(STATUS_ALIASES)
    reasons.flag(~status.isin(VALID_STATUS), "unknown status")

    # Standardise dimensions
    df["category"] = df["category"].fillna("Unknown").str.title()
    df["region"] = df["region"].fillna("Unknown").str.title()
    df["payment_type"] = df["payment_type"].fillna("unknown").str.lower()
    df["status"] = status

    df["order_date"] = order_date
    df["quantity"] = qty
    df["unit_price"] = price
    df["discount"] = discount

    return _finalise(
        raw_rows=raw, df=df, reasons=reasons, rows_read=rows_read,
        key="sale_key", columns=SALES_COLUMNS, build=_build_sales,
    )


def _build_sales(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["sale_key"] = df["order_id"] + "|" + df["product_id"]
    return df


def _enrich_sales(df: pd.DataFrame) -> pd.DataFrame:
    d = df["order_date"]
    df["quantity"] = df["quantity"].astype(int)
    df["unit_price"] = df["unit_price"].round(2)
    df["gross_revenue"] = (df["quantity"] * df["unit_price"]).round(2)
    df["net_revenue"] = (df["gross_revenue"] * (1 - df["discount"])).round(2)
    df["order_month"] = d.dt.strftime("%Y-%m")
    df["order_week"] = (d - pd.to_timedelta(d.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
    df["order_date"] = d.dt.date
    return df


# ---------------------------------------------------------------- expenses
def clean_expenses(raw: pd.DataFrame) -> CleanResult:
    df = _normalise_columns(raw)
    _require(df, EXPENSE_REQUIRED)
    rows_read = len(df)

    for c in ("expense_id", "category", "vendor"):
        df[c] = _strip(df[c])

    reasons = _Reasons(df.index)
    reasons.flag(df["expense_id"].isna(), "missing expense_id")

    expense_date = _parse_dates(df["expense_date"])
    reasons.flag(expense_date.isna(), "invalid expense_date")
    reasons.flag(expense_date > _today(), "expense_date in the future")

    amount = pd.to_numeric(df["amount"], errors="coerce")
    reasons.flag(amount.isna() | (amount <= 0), "invalid amount")

    df["category"] = df["category"].fillna("Uncategorised").str.title()
    df["vendor"] = df["vendor"].fillna("Unknown").str.title()
    df["expense_date"] = expense_date
    df["amount"] = amount

    return _finalise(
        raw_rows=raw, df=df, reasons=reasons, rows_read=rows_read,
        key="expense_id", columns=EXPENSE_COLUMNS, build=lambda d: d,
    )


def _enrich_expenses(df: pd.DataFrame) -> pd.DataFrame:
    d = df["expense_date"]
    df["amount"] = df["amount"].round(2)
    df["expense_month"] = d.dt.strftime("%Y-%m")
    df["expense_date"] = d.dt.date
    return df


# ------------------------------------------------------------------ shared
_ENRICHERS = {"sale_key": _enrich_sales, "expense_id": _enrich_expenses}


def _finalise(*, raw_rows: pd.DataFrame, df: pd.DataFrame, reasons: _Reasons,
              rows_read: int, key: str, columns: list[str], build) -> CleanResult:
    bad = reasons.rejected_mask
    rejected = raw_rows.loc[bad].copy()
    rejected["reject_reason"] = reasons.values.loc[bad]

    valid = build(df.loc[~bad])
    before = len(valid)
    valid = valid.drop_duplicates(subset=[key], keep="last")   # last record wins
    rows_deduped = before - len(valid)

    valid = _ENRICHERS[key](valid)
    clean = valid[columns].reset_index(drop=True)

    return CleanResult(
        clean=clean,
        rejected=rejected.reset_index(drop=True),
        rows_read=rows_read,
        rows_rejected=int(bad.sum()),
        rows_deduped=rows_deduped,
        reject_reasons=_summarise_reasons(reasons.values),
    )
