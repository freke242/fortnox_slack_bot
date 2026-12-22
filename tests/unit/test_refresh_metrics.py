"""Unit tests for the token-refresh timing helpers (ticket 017)."""
import unittest

from src.refresh_metrics import (
    DEFAULT_REFRESH_TIMEOUT_SECONDS,
    format_ms,
    is_slow,
    is_slow_save,
    percentage_of_budget,
    slow_line,
    slow_save_line,
    success_line,
)


class PercentageTests(unittest.TestCase):
    def test_default_budget_is_45_seconds(self):
        self.assertEqual(DEFAULT_REFRESH_TIMEOUT_SECONDS, 45)

    def test_220ms_is_about_half_a_percent(self):
        self.assertAlmostEqual(percentage_of_budget(220, 45), 0.489, places=2)

    def test_zero_or_negative_budget_is_safe(self):
        self.assertEqual(percentage_of_budget(220, 0), 0.0)
        self.assertEqual(percentage_of_budget(None, 45), 0.0)

    def test_slow_threshold_is_a_quarter_of_the_budget(self):
        self.assertFalse(is_slow(11000, 45))
        self.assertTrue(is_slow(11250, 45))
        self.assertTrue(is_slow(20000, 45))

    def test_slow_save_threshold(self):
        self.assertFalse(is_slow_save(1999))
        self.assertTrue(is_slow_save(2000))
        self.assertTrue(is_slow_save(3500))


class FormatTests(unittest.TestCase):
    def test_format_ms(self):
        self.assertEqual(format_ms(0), "0 ms")
        self.assertEqual(format_ms(218), "218 ms")
        self.assertEqual(format_ms(None), "0 ms")
        self.assertEqual(format_ms(1234), "1.2 s")
        self.assertEqual(format_ms(65000), "1 min 5 s")

    def test_success_line_quotes_the_budget(self):
        line = success_line(218, 221, 3, 45)
        self.assertIn("218 ms", line)
        self.assertIn("45000 ms budget", line)
        self.assertIn("0.5%", line)
        self.assertIn("saved in 3 ms", line)
        self.assertIn("total 221 ms", line)

    def test_slow_and_save_lines_name_the_risk(self):
        self.assertIn("27%", slow_line(12340, 45))
        self.assertIn("grant is only safe", slow_save_line(2500, "database"))


if __name__ == "__main__":
    unittest.main()
