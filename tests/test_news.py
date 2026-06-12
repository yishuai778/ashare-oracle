import unittest

from ashare_alert.config import Settings
from ashare_alert.news import analyze_news, attach_news_to_report


class NewsAnalysisTests(unittest.TestCase):
    def test_analyze_news_finds_sector_heat_and_stock_benefit(self):
        sectors = [
            {"rank": 1, "name": "电力", "stocks": [{"code": "001896", "name": "豫能控股", "sector": "电力", "dragon_rank": "龙1"}]},
            {"rank": 2, "name": "算力硬件", "stocks": [{"code": "002463", "name": "沪电股份", "sector": "算力硬件", "dragon_rank": "龙1"}]},
        ]
        stocks = [stock for sector in sectors for stock in sector["stocks"]]
        items = [
            {
                "time": "2026-06-12 08:00:00",
                "title": "国家能源局推进电力保供和容量电价机制",
                "content": "电力 火电 容量电价 政策利好",
                "source": "test",
                "scope": "domestic_policy",
                "url": "",
            },
            {
                "time": "2026-06-12 08:05:00",
                "title": "豫能控股受益区域电力保供政策",
                "content": "豫能控股 电力 政策 支持",
                "source": "test",
                "scope": "stock",
                "url": "",
            },
        ]
        analysis = analyze_news(items, sectors, stocks, Settings())
        self.assertGreaterEqual(analysis["sector_heat"][0]["news_count"], 1)
        self.assertEqual(analysis["stock_benefits"][0]["code"], "001896")
        self.assertIn("利好", analysis["stock_benefits"][0]["level"])

    def test_attach_news_to_report_sets_sector_and_stock_fields(self):
        sectors = [{"rank": 1, "name": "电力", "stocks": [{"code": "001896", "name": "豫能控股"}]}]
        analysis = {
            "sector_heat": [{"sector": "电力", "news_count": 2}],
            "stock_benefits": [{"code": "001896", "level": "重大直接利好"}],
        }
        attach_news_to_report(sectors, analysis)
        self.assertEqual(sectors[0]["news_heat"]["news_count"], 2)
        self.assertEqual(sectors[0]["stocks"][0]["news_benefit"]["level"], "重大直接利好")


if __name__ == "__main__":
    unittest.main()
