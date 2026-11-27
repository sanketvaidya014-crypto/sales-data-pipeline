"""Database layer: schema bootstrap, run log, and the staging -> warehouse load.

Load pattern (one transaction per file):
    1. replace staging with the cleaned rows
    2. run SQL data-quality checks on staging  -> any failed 'error' check rolls everything back
    3. upsert into the fact table by business key (DELETE matching keys, INSERT from staging)
    4. reconcile: every staged key must now exist in the fact table
This is portable SQL, idempotent, and leaves the warehouse untouched when a check fails.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from . import config, quality
from .datasets import DatasetSpec

log = logging.getLogger(__name__)


def get_engine(url: str | None = None) -> Engine:
    return create_engine(url or config.DATABASE_URL)


def _statements(sql_text: str) -> list[str]:
    lines = [ln for ln in sql_text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def init_schema(engine: Engine) -> None:
    """Create tables and (re)create KPI views. Safe to run on every execution."""
    with engine.begin() as conn:
        for sql_file in sorted(config.SQL_DIR.glob("*.sql")):
            for stmt in _statements(sql_file.read_text(encoding="utf-8")):
                conn.execute(text(stmt))


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def already_loaded(engine: Engine, file_hash: str) -> bool:
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT 1 FROM etl_run_log WHERE file_hash = :h AND status = 'success'"),
            {"h": file_hash},
        ).first()
    return row is not None


def log_run(engine: Engine, **f) -> None:
    f.setdefault("message", None)
    for k in ("rows_read", "rows_rejected", "rows_deduped", "rows_loaded"):
        f.setdefault(k, None)
    f["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO etl_run_log (run_id, file_name, file_hash, dataset, status, "
                 "rows_read, rows_rejected, rows_deduped, rows_loaded, message, started_at, "
                 "finished_at) VALUES (:run_id, :file_name, :file_hash, :dataset, :status, "
                 ":rows_read, :rows_rejected, :rows_deduped, :rows_loaded, :message, "
                 ":started_at, :finished_at)"),
            f,
        )


def load_dataset(engine: Engine, spec: DatasetSpec, df: pd.DataFrame, run_id: str) -> int:
    """Load cleaned rows. Returns the number of rows upserted into the fact table."""
    results: list[quality.CheckResult] = []
    try:
        with engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {spec.stg_table}"))
            df.to_sql(spec.stg_table, conn, if_exists="append", index=False, chunksize=5000)

            results = quality.run_checks(conn, spec.checks, spec.stg_table)
            failed = [r for r in results if r.severity == "error" and not r.passed]
            if failed:
                raise quality.DataQualityError(failed)

            cols = ", ".join(spec.columns)
            conn.execute(text(
                f"DELETE FROM {spec.fact_table} "
                f"WHERE {spec.key} IN (SELECT {spec.key} FROM {spec.stg_table})"))
            conn.execute(text(
                f"INSERT INTO {spec.fact_table} ({cols}) "
                f"SELECT {cols} FROM {spec.stg_table}"))

            loaded = conn.execute(text(
                f"SELECT COUNT(*) FROM {spec.fact_table} "
                f"WHERE {spec.key} IN (SELECT {spec.key} FROM {spec.stg_table})")).scalar()
            if loaded != len(df):
                raise RuntimeError(f"Reconciliation failed: staged {len(df)}, found {loaded}")

            quality.save_results(conn, run_id, spec.name, results)
            for r in results:
                if not r.passed:
                    log.warning("DQ warning [%s] %s: %d row(s)", spec.name, r.name, r.violations)
            return int(loaded)
    except quality.DataQualityError:
        with engine.begin() as conn:           # keep the evidence even though the load rolled back
            quality.save_results(conn, run_id, spec.name, results)
        raise
