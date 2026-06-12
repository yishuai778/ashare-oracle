import unittest

import pandas as pd

from ashare_alert.indicators import pivot_points, rsi


class IndicatorTests(unittest.TestCase):
    def test_pivot_points(self):
        values = pivot_points(10, 8, 9)
        self.assertEqual(values["pivot"], 9)
        self.assertEqual(values["s1"], 8)
        self.assertEqual(values["s2"], 7)

    def test_rsi_bounds(self):
        value = rsi(pd.Series([1, 2, 3, 2, 4, 5, 6]))
        self.assertGreaterEqual(value, 0)
        self.assertLessEqual(value, 100)


if __name__ == "__main__":
    unittest.main()

