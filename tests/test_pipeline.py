import tempfile
import unittest

from ashare_alert.config import DataSettings, RunSettings, Settings
from ashare_alert.pipeline import run_daily


class PipelineTests(unittest.TestCase):
    def test_daily_generates_outputs_with_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                run=RunSettings(report_dir=f"{tmp}/reports", run_dir=f"{tmp}/runs"),
                data=DataSettings(use_akshare=False, use_yfinance=False),
            )
            result = run_daily("2026-06-12", settings)
            self.assertTrue(result["outputs"]["markdown"].endswith(".md"))
            self.assertTrue(result["outputs"]["html"].endswith(".html"))
            self.assertTrue(result["outputs"]["run_json"].endswith(".json"))
            self.assertGreaterEqual(len(result["selected"]), 1)
            self.assertIn("news", result)
            self.assertGreaterEqual(result["news"]["items_count"], 1)
            self.assertIn("news", result["data_sources"])


if __name__ == "__main__":
    unittest.main()
