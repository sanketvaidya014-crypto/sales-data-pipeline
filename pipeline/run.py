"""Command-line entry point.

    python -m pipeline.run                         # ingest data/incoming, then daily report
    python -m pipeline.run --report weekly
    python -m pipeline.run --skip-ingest --report weekly --as-of 2026-11-22
Exit code: 0 = all good, 1 = at least one file failed (so cron / Airflow can alert).
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
import uuid
from datetime import date, datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pandas as pd

from . import config, load, report
from .datasets import match_dataset

log = logging.getLogger("pipeline")


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if root.handlers:
        return
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    fileh = RotatingFileHandler(config.LOG_DIR / "pipeline.log", maxBytes=2_000_000, backupCount=3,
                                encoding="utf-8")
    fileh.setFormatter(fmt)
    root.addHandler(console)
    root.addHandler(fileh)


def _archive(path: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    shutil.move(str(path), folder / f"{stamp}_{path.name}")


def _read_csv(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, dtype=str, encoding="utf-8-sig", skipinitialspace=True)
    except UnicodeDecodeError:                      # typical for CSVs exported from Excel
        return pd.read_csv(path, dtype=str, encoding="latin-1", skipinitialspace=True)


def process_file(engine, path: Path) -> str:
    """Returns 'loaded', 'skipped' or 'failed'."""
    spec = match_dataset(path.name)
    if spec is None:
        log.warning("Skipping %s: name must start with one of: sales, expenses", path.name)
        return "skipped"

    file_hash = load.file_sha256(path)
    if load.already_loaded(engine, file_hash):
        log.info("Skipping %s: identical file already loaded", path.name)
        _archive(path, config.PROCESSED_DIR)
        return "skipped"

    run_id = uuid.uuid4().hex
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    base = dict(run_id=run_id, file_name=path.name, file_hash=file_hash, dataset=spec.name,
                started_at=started)
    try:
        result = spec.cleaner(_read_csv(path))
        if result.rows_rejected:
            config.REJECTED_DIR.mkdir(parents=True, exist_ok=True)
            rej = config.REJECTED_DIR / f"{datetime.now():%Y%m%dT%H%M%S}_{path.stem}_rejected.csv"
            result.rejected.to_csv(rej, index=False)
            log.warning("%s: %d row(s) rejected %s -> %s", path.name, result.rows_rejected,
                        result.reject_reasons, rej.name)
        loaded = load.load_dataset(engine, spec, result.clean, run_id)
        load.log_run(engine, status="success", rows_read=result.rows_read,
                     rows_rejected=result.rows_rejected, rows_deduped=result.rows_deduped,
                     rows_loaded=loaded, **base)
        log.info("%s: loaded %d row(s) (read %d, rejected %d, deduped %d)", path.name, loaded,
                 result.rows_read, result.rows_rejected, result.rows_deduped)
        _archive(path, config.PROCESSED_DIR)
        return "loaded"
    except Exception as exc:        # SchemaError, DataQualityError or anything unexpected
        log.error("%s FAILED: %s", path.name, exc)
        log.debug("details", exc_info=True)
        load.log_run(engine, status="failed", message=str(exc)[:500], **base)
        _archive(path, config.FAILED_DIR)
        return "failed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CSV -> SQL -> KPI report pipeline")
    ap.add_argument("--input", type=Path, default=None, help="folder with CSV files")
    ap.add_argument("--report", choices=["daily", "weekly", "none"], default="daily")
    ap.add_argument("--as-of", type=date.fromisoformat, default=None,
                    help="report end date (YYYY-MM-DD); default = latest sales date")
    ap.add_argument("--skip-ingest", action="store_true", help="only build report and exports")
    args = ap.parse_args(argv)

    config.ensure_dirs()
    _setup_logging()
    engine = load.get_engine()
    load.init_schema(engine)

    outcomes = {"loaded": 0, "skipped": 0, "failed": 0}
    if not args.skip_ingest:
        folder = args.input or config.INCOMING_DIR
        files = sorted(folder.glob("*.csv"))
        log.info("Found %d CSV file(s) in %s", len(files), folder)
        for f in files:
            outcomes[process_file(engine, f)] += 1
        log.info("Ingest summary: %s", outcomes)

    for p in report.export_views(engine):
        log.debug("exported %s", p.name)
    if args.report != "none":
        path = report.build_report(engine, args.report, args.as_of)
        if path:
            log.info("Report written: %s", path)
        else:
            log.warning("No sales data yet, report not generated")

    return 1 if outcomes["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
