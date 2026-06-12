import unittest

from ashare_alert.report import render_html, render_markdown


class ReportRenderTests(unittest.TestCase):
    def test_news_items_render_links_in_markdown_and_html(self):
        result = {
            "date": "2026-06-12",
            "data_sources": {"news": "akshare_news"},
            "global_markets": [],
            "oracle": {"market_view": "测试"},
            "news": {
                "items_count": 1,
                "source": "akshare_news",
                "sector_heat": [],
                "stock_benefits": [],
                "top_news": [
                    {
                        "source": "东方财富快讯",
                        "title": "测试新闻",
                        "url": "https://example.com/news",
                    }
                ],
            },
            "sectors": [],
            "warnings": [],
        }
        markdown = render_markdown(result)
        html = render_html(result, markdown)
        self.assertIn("[《测试新闻》](https://example.com/news)", markdown)
        self.assertIn('<a href="https://example.com/news"', html)


if __name__ == "__main__":
    unittest.main()
