"""Airflow DAG (Airflow >= 2.4). Copy to your dags/ folder and set PIPELINE_HOME.

The pipeline is a plain CLI, so Airflow only schedules, retries and alerts; no business logic
lives here. Non-zero exit codes mark the task failed.
"""
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

HOME = os.getenv("PIPELINE_HOME", "/opt/sales_pipeline")
PY = f"cd {HOME} && .venv/bin/python -m pipeline.run"

with DAG(
    dag_id="sales_csv_to_dashboard",
    description="Ingest daily sales/expense CSVs, update the warehouse, publish reports",
    schedule="0 6 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10), "email_on_failure": False},
    tags=["etl", "sales"],
) as dag:
    ingest_and_daily_report = BashOperator(
        task_id="ingest_and_daily_report",
        bash_command=f"{PY} --report daily",
    )
    weekly_report_on_mondays = BashOperator(
        task_id="weekly_report_on_mondays",
        bash_command=f'if [ "$(date +%u)" = "1" ]; then {PY} --skip-ingest --report weekly; '
                     f'else echo "not Monday, skipping"; fi',
    )
    ingest_and_daily_report >> weekly_report_on_mondays
