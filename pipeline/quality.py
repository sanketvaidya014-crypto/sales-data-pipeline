"""SQL data-quality checks.

Checks run against the *staging* table inside the load transaction. Each check is a query
that returns a violation count (0 = pass). A failing 'error' check rolls the load back, so
bad data never reaches the warehouse; a failing 'warn' check is recorded and reported.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class Check:
    name: str
    severity: str          # "error" | "warn"
    description: str
    sql: str               # must contain {t} (table name) and return one number


@dataclass
class CheckResult:
    name: str
    severity: str
    description: str
    violations: int

    @property
    def passed(self) -> bool:
        return self.violations == 0


class DataQualityError(RuntimeError):
    def __init__(self, failed: list[CheckResult]) -> None:
        self.failed = failed
        super().__init__("; ".join(f"{r.name} ({r.violations})" for r in failed))


SALES_CHECKS = [
    Check("rows_present", "error", "Staging must contain at least one valid row",
          "SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END FROM {t}"),
    Check("negative_revenue", "error", "net_revenue must not be negative",
          "SELECT COUNT(*) FROM {t} WHERE net_revenue < 0"),
    Check("net_exceeds_gross", "error", "net_revenue must not exceed gross_revenue",
          "SELECT COUNT(*) FROM {t} WHERE net_revenue > gross_revenue + 0.01"),
    Check("future_order_dates", "error", "order_date must not be in the future",
          "SELECT COUNT(*) FROM {t} WHERE order_date > CURRENT_DATE"),
    Check("unknown_category", "warn", "Rows with a missing category",
          "SELECT COUNT(*) FROM {t} WHERE category = 'Unknown'"),
    Check("price_outlier", "warn", "unit_price above 100,000 (possible extra-zero typo)",
          "SELECT COUNT(*) FROM {t} WHERE unit_price > 100000"),
    Check("cancellation_spike", "warn", "More than 30% of lines are cancelled",
          "SELECT CASE WHEN 1.0 * SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) "
          "/ NULLIF(COUNT(*), 0) > 0.3 THEN 1 ELSE 0 END FROM {t}"),
]

EXPENSE_CHECKS = [
    Check("rows_present", "error", "Staging must contain at least one valid row",
          "SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END FROM {t}"),
    Check("non_positive_amount", "error", "amount must be greater than zero",
          "SELECT COUNT(*) FROM {t} WHERE amount <= 0"),
    Check("future_expense_dates", "error", "expense_date must not be in the future",
          "SELECT COUNT(*) FROM {t} WHERE expense_date > CURRENT_DATE"),
    Check("uncategorised", "warn", "Rows with a missing category",
          "SELECT COUNT(*) FROM {t} WHERE category = 'Uncategorised'"),
]


def run_checks(conn, checks: list[Check], table: str) -> list[CheckResult]:
    from sqlalchemy import text   # imported lazily so the check definitions stay importable anywhere
    results = []
    for c in checks:
        n = conn.execute(text(c.sql.format(t=table))).scalar() or 0
        results.append(CheckResult(c.name, c.severity, c.description, int(n)))
    return results


def save_results(conn, run_id: str, dataset: str, results: list[CheckResult]) -> None:
    from sqlalchemy import text
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for r in results:
        conn.execute(
            text("INSERT INTO dq_check_results "
                 "(run_id, dataset, check_name, severity, violations, passed, checked_at) "
                 "VALUES (:run_id, :dataset, :name, :severity, :violations, :passed, :now)"),
            {"run_id": run_id, "dataset": dataset, "name": r.name, "severity": r.severity,
             "violations": r.violations, "passed": int(r.passed), "now": now},
        )
