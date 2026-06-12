import unittest

import pandas as pd

from ashare_alert.config import FeeSettings, Settings
from ashare_alert.screener import analyze_candidates, fee_breakeven_pct, merge_candidate_sources


class RuleTests(unittest.TestCase):
    def test_fee_breakeven_positive(self):
        self.assertGreater(fee_breakeven_pct(FeeSettings()), 0)

    def test_candidate_merge_dedupes_code(self):
        df = pd.DataFrame([
            {"code": "1896", "name": "A"},
            {"code": "001896", "name": "B"},
        ])
        merged = merge_candidate_sources(df)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged.iloc[0]["code"], "001896")

    def test_analyze_candidate_generates_discipline(self):
        settings = Settings()
        candidates = pd.DataFrame([
            {
                "code": "001896",
                "name": "豫能控股",
                "sector": "电力",
                "prev_close": 10.0,
                "close": 10.2,
                "high": 10.5,
                "low": 9.4,
                "turnover_rate": 15,
                "float_market_cap_bil": 80,
                "limit_up_count": 1,
                "consecutive_limit_count": 0,
                "profit_pressure": 0.4,
                "bias_pct": 5,
            }
        ])
        history = pd.DataFrame([
            {"code": "001896", "date": "2026-06-10", "open": 9, "high": 10, "low": 8.8, "close": 9.8, "volume": 1, "amount": 9.8},
            {"code": "001896", "date": "2026-06-11", "open": 10, "high": 10.5, "low": 9.4, "close": 10.2, "volume": 1, "amount": 10.2},
        ])
        ticks = pd.DataFrame(columns=["code", "time", "price", "volume"])
        result = analyze_candidates(candidates, history, ticks, settings, "2026-06-12")
        self.assertEqual(len(result), 1)
        self.assertIn("低吸", result[0]["discipline"]["buy_text"])
        self.assertTrue(result[0]["quant"]["level"])


if __name__ == "__main__":
    unittest.main()
