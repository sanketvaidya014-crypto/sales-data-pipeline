"""End-to-end run on a temporary SQLite database. Needs SQLAlchemy (skipped otherwise)."""
import importlib.util
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

HAS_SA = importlib.util.find_spec("sqlalchemy") is not None


@unittest.skipUnless(HAS_SA, "SQLAlchemy not installed")
class EndToEndTests(unittest.TestCase):
    def setUp(self):
        from pipeline import config
        import scripts.generate_sample_data as gen   # noqa: F401  (ensures the generator imports)
        self.tmp = Path(tempfile.mkdtemp())
        self.config = config
        self._saved = {k: getattr(config, k) for k in (
            "DATA_DIR", "INCOMING_DIR", "PROCESSED_DIR", "FAILED_DIR", "REJECTED_DIR",
            "REPORTS_DIR", "EXPORTS_DIR", "LOG_DIR", "DATABASE_URL")}
        config.DATA_DIR = self.tmp
        for name in ("INCOMING", "PROCESSED", "FAILED", "REJECTED", "REPORTS", "EXPORTS"):
            setattr(config, f"{name}_DIR", self.tmp / name.lower())
        config.LOG_DIR = self.tmp / "logs"
        config.DATABASE_URL = f"sqlite:///{self.tmp / 'test.db'}"

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(self.config, k, v)

    def generate(self, days=4):
        import subprocess, sys
        root = Path(__file__).resolve().parent.parent
        subprocess.run([sys.executable, str(root / "scripts" / "generate_sample_data.py"),
                        "--days", str(days), "--out", str(self.config.INCOMING_DIR)], check=True)

    def test_full_run_is_idempotent_and_reports(self):
        from sqlalchemy import text
        from pipeline import load, run
        self.generate()
        self.assertEqual(run.main(["--report", "weekly"]), 0)

        engine = load.get_engine()
        with engine.connect() as c:
            sales = c.execute(text("SELECT COUNT(*) FROM fact_sales")).scalar()
            logged = c.execute(text("SELECT COUNT(*) FROM etl_run_log WHERE status='success'")).scalar()
        self.assertGreater(sales, 100)
        self.assertGreaterEqual(logged, 4)
        self.assertTrue(list(self.config.REPORTS_DIR.glob("weekly_*.md")))
        self.assertTrue(list(self.config.REJECTED_DIR.glob("*_rejected.csv")))
        self.assertTrue((self.config.EXPORTS_DIR / "vw_daily_kpis.csv").exists())

        # Re-delivering the same files must not change anything
        self.generate()
        self.assertEqual(run.main(["--report", "none"]), 0)
        with engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT COUNT(*) FROM fact_sales")).scalar(), sales)

    def test_bad_schema_file_goes_to_failed(self):
        from pipeline import run
        self.config.ensure_dirs()
        (self.config.INCOMING_DIR / "sales_broken.csv").write_text("a,b\n1,2\n")
        self.assertEqual(run.main(["--report", "none"]), 1)
        self.assertTrue(list(self.config.FAILED_DIR.glob("*sales_broken.csv")))


if __name__ == "__main__":
    unittest.main()
