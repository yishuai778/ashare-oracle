import unittest

import pandas as pd

from ashare_alert.quant import analyze_tick_advice, normalize_sina_ticks, normalize_tencent_ticks


class TickAdviceTests(unittest.TestCase):
    def test_normalize_tencent_ticks_keeps_hands(self):
        raw = pd.DataFrame([
            {"成交时间": "09:30:00", "成交价格": 10.0, "成交量": 10000, "成交金额": 10000000, "性质": "买盘"}
        ])
        df = normalize_tencent_ticks(raw, "001896")
        self.assertEqual(df.iloc[0]["volume_hands"], 10000)
        self.assertEqual(df.iloc[0]["side"], "买盘")

    def test_normalize_sina_ticks_converts_shares_to_hands_and_dedupes(self):
        raw = pd.DataFrame([
            {"ticktime": "09:30:00", "price": 10.0, "volume": 1000000, "kind": "U"},
            {"ticktime": "09:30:00", "price": 10.0, "volume": 1000000, "kind": "U"},
        ])
        df = normalize_sina_ticks(raw, "001896")
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["volume_hands"], 10000)
        self.assertEqual(df.iloc[0]["side"], "买盘")

    def test_analyze_tick_advice_finds_big_orders_and_sprint(self):
        rows = [
            {"成交时间": "09:29:00", "成交价格": 10.0, "成交量": 100, "成交金额": 100000, "性质": "买盘"}
        ]
        for idx in range(10):
            rows.append({
                "成交时间": f"09:30:{idx * 3:02d}",
                "成交价格": 10 + idx * 0.08,
                "成交量": 10000 + idx * 100,
                "成交金额": 1000000,
                "性质": "买盘",
            })
        rows.append({"成交时间": "09:31:00", "成交价格": 10.9, "成交量": 100000, "成交金额": 109000000, "性质": "买盘"})
        rows.append({"成交时间": "09:32:00", "成交价格": 10.85, "成交量": 100, "成交金额": 108500, "性质": "卖盘"})
        raw = pd.DataFrame(rows)
        stock = {
            "code": "001896",
            "price": 10.9,
            "pivot": {"s1": 10.0},
            "discipline": {"low_buy_zone": [9.5, 10.0], "sell_zone": [11.5, 12.0]},
        }
        advice = analyze_tick_advice({"tencent": raw, "source_status": {"tencent": "ok", "sina": "not_requested"}}, stock)
        self.assertEqual(advice["primary_source"], "tencent")
        self.assertGreaterEqual(len(advice["big_orders"]), 1)
        self.assertGreaterEqual(len(advice["sprint_minutes"]), 1)
        self.assertTrue(any(item["name"] == "10点前" for item in advice["phase_analysis"]))
        self.assertIn("承接", advice["trade_advice"])


if __name__ == "__main__":
    unittest.main()
