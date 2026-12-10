import unittest

from calcver import next_version, valid_date


class CalVerTests(unittest.TestCase):
    def test_first_deployment_starts_at_one(self):
        self.assertEqual(next_version("26.12.10", []), "26.12.10.1")

    def test_counts_deployed_and_reserved_tags_for_the_same_day(self):
        refs = [
            "refs/tags/v26.12.10.1",
            "refs/tags/deploy-reservation-26.12.10.3",
            "refs/tags/v26.12.09.99",
            "refs/tags/v0.1.2",
            "refs/tags/other-26.12.10.50",
        ]
        self.assertEqual(next_version("26.12.10", refs), "26.12.10.4")

    def test_new_day_resets_sequence(self):
        refs = [
            "refs/tags/v26.12.09.8",
            "refs/tags/deploy-reservation-26.12.10.4",
        ]
        self.assertEqual(next_version("26.12.11", refs), "26.12.11.1")

    def test_calendar_date_validation(self):
        for value in ("26.12.10", "24.02.29", "00.01.01"):
            with self.subTest(value=value):
                self.assertTrue(valid_date(value))
        for value in ("26.13.10", "26.02.30", "26.04.31", "2026.12.10", ""):
            with self.subTest(value=value):
                self.assertFalse(valid_date(value))

    def test_invalid_calver_date_is_rejected(self):
        with self.assertRaises(ValueError):
            next_version("26.02.30", [])


if __name__ == "__main__":
    unittest.main()
