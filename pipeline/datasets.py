"""Dataset registry: how each kind of CSV is recognised, cleaned, checked and loaded.

Adding a new feed (e.g. returns, inventory) = add a cleaner, a DDL block, a check list and
one DatasetSpec here. Nothing else in the pipeline changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import cleaning, quality


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    file_prefix: str            # e.g. sales_2026-11-26.csv  ->  "sales"
    stg_table: str
    fact_table: str
    key: str                    # business key used for idempotent upserts
    columns: list[str]
    cleaner: Callable[..., cleaning.CleanResult]
    checks: list[quality.Check]


SALES = DatasetSpec("sales", "sales", "stg_sales", "fact_sales", "sale_key",
                    cleaning.SALES_COLUMNS, cleaning.clean_sales, quality.SALES_CHECKS)
EXPENSES = DatasetSpec("expenses", "expenses", "stg_expenses", "fact_expenses", "expense_id",
                       cleaning.EXPENSE_COLUMNS, cleaning.clean_expenses, quality.EXPENSE_CHECKS)

REGISTRY = [SALES, EXPENSES]


def match_dataset(filename: str) -> DatasetSpec | None:
    name = filename.lower()
    for spec in REGISTRY:
        if name.startswith(spec.file_prefix):
            return spec
    return None
