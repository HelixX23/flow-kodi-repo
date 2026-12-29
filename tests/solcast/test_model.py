"""Power/energy checks with real system time-zone transitions."""

import os
import time
import unittest
from datetime import date, datetime, timedelta, timezone


from solcast_resources.lib.solar_model import build


def epoch(year, month, day, hour=0, minute=0):
    return int(datetime(year, month, day, hour, minute).timestamp())


def constant(start, hours, power):
    return [(start + i * 1800, power) for i in range(1, hours * 2 + 1)]


@unittest.skipUnless(hasattr(time, "tzset"), "These tests switch the process time zone")
class ModelTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.zone, os.environ.get("TZ"))
        self.zone("Europe/Berlin")
        self.start = epoch(2026, 12, 29)

    @staticmethod
    def zone(name):
        if name is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = name
        time.tzset()

    def test_calendar_boundaries_and_roof_order(self):
        week = build([constant(self.start, 168, 1.5),
                      constant(self.start, 168, 2.0)], self.start + 9 * 3600 + 900)
        self.assertEqual(len(week), 7)
        for i, rows in enumerate(week):
            self.assertEqual(len(rows), 3)
            for entry, power in zip(rows, (3.5, 1.5, 2.0)):
                self.assertEqual(entry["date"], date(2026, 12, 29) + timedelta(days=i))
                self.assertEqual(entry["kwh"], power * 24)
                self.assertEqual(entry["before"], power * 12)
                self.assertEqual(entry["after"], power * 12)
                self.assertEqual(entry["current"], power if i == 0 else None)
                self.assertEqual(entry["remaining"], power * 14.75 if i == 0 else None)
                self.assertEqual(entry["points"][0], (0.25, power))
                self.assertEqual(entry["points"][-1], (23.75, power))
                self.assertFalse(entry["partial"])

    def test_disjoint_peaks_combined_by_time_not_sum_of_maxima(self):
        east = constant(self.start, 24, 0)
        west = east.copy()
        east[21] = (east[21][0], 4)
        west[29] = (west[29][0], 5)
        both, se, sw = build([east, west], self.start + 10 * 3600 + 2700)[0]
        self.assertEqual((both["kwh"], both["remaining"]), (4.5, 3.5))
        self.assertEqual((both["current"], both["peak"], both["peak_time"]), (4, 5, 14.5))
        self.assertEqual((se["peak_time"], sw["peak_time"]), (10.5, 14.5))
        self.assertEqual(both["points"][21], (10.75, 4))

    def test_exclusive_end_deduplication_and_midnight(self):
        data = constant(self.start, 48, 0)
        # A stale duplicate is replaced. An interval ending now is already over.
        data.extend([(self.start, 99), (self.start + 1800, 7),
                     (self.start + 3600, 2), (self.start + 86400, 4)])
        days = build([data], self.start + 1800)
        total, single = days[0]
        self.assertEqual(total, single)
        self.assertEqual(total["current"], 2)
        self.assertEqual(total["kwh"], 6.5)
        self.assertEqual(total["remaining"], 3)
        self.assertEqual(days[1][0]["kwh"], 0)

    def test_missing_past_still_allows_remaining(self):
        forecast = constant(self.start + 12 * 3600, 12, 2)
        row = build([forecast], self.start + 12 * 3600 + 900)[0][0]
        self.assertTrue(row["partial"])
        self.assertIsNone(row["kwh"])
        self.assertIsNone(row["before"])
        self.assertEqual(row["after"], 24)
        self.assertEqual(row["remaining"], 23.5)
        self.assertEqual(row["current"], 2)
        self.assertEqual(row["peak_time"], 12)
        self.assertEqual(row["points"][23], (11.75, None))

    def test_gap_in_one_roof_invalidates_only_affected_combined_values(self):
        data = constant(self.start, 24, 2)
        missing = data[:25] + data[26:]
        total, a, b = build([data, missing], self.start + 12 * 3600 + 1800)[0]
        self.assertEqual(total["before"], 48)
        self.assertEqual(a["current"], 2)
        self.assertEqual(a["kwh"], 48)
        for row in (total, b):
            self.assertTrue(row["partial"])
            for key in ("current", "remaining", "after", "kwh"):
                self.assertIsNone(row[key])
            self.assertEqual(row["points"][25], (12.75, None))
        self.assertEqual(total["peak"], 4)

    def test_no_spurious_zero_for_empty_site_or_bad_data(self):
        bad = [(self.start + 1800, v) for v in (None, float("nan"), float("inf"), -2)]
        for missing in ([], bad):
            total, one, two = build([constant(self.start, 24, 0), missing], self.start)[0]
            self.assertEqual(one["kwh"], 0)
            self.assertEqual(one["current"], 0)
            for row in (total, two):
                self.assertTrue(row["partial"])
                for key in ("current", "remaining", "before", "after", "kwh",
                            "peak", "peak_time"):
                    self.assertIsNone(row[key])
                self.assertTrue(all(power is None for _, power in row["points"]))

    def test_short_and_long_days(self):
        for month, day, hours in ((3, 29, 23), (10, 25, 25)):
            with self.subTest(month=month):
                start = epoch(2026, month, day)
                normal_day = start + hours * 3600
                days = build([constant(start, hours, 1) +
                              constant(normal_day, 24, 2)], start)
                row = days[0][0]
                self.assertEqual(row["kwh"], hours)
                self.assertEqual(row["before"], hours - 12)
                self.assertEqual(row["after"], 12)
                self.assertEqual(row["remaining"], hours)
                self.assertEqual(days[1][0]["kwh"], 48)
                self.assertFalse(row["partial"])
                x = [hour for hour, _ in row["points"]]
                self.assertEqual(x, sorted(set(x)))

    def test_repeated_hour_shows_both_instants_and_averages_only_for_plot(self):
        start = epoch(2026, 10, 25)
        first = int(datetime(2026, 10, 25, tzinfo=timezone.utc).timestamp())
        second = first + 3600
        data = constant(start, 25, 0) + [(first + 1800, 1), (second + 1800, 5)]
        a = build([data], first)[0][0]
        b = build([data], second)[0][0]
        self.assertEqual((a["current"], b["current"]), (1, 5))
        self.assertEqual((a["remaining"], b["remaining"]), (3, 2.5))
        self.assertEqual((a["kwh"], b["kwh"]), (3, 3))
        self.assertEqual(dict(a["points"])[2.25], 3)

    def test_local_quarter_hour_offset_clips_interval_energy(self):
        self.zone("Asia/Kathmandu")
        start = epoch(2026, 12, 29)
        data = constant(start - 900, 25, 0)
        data.extend([(start + 900, 4), (start + 12 * 3600 + 900, 8),
                     (start + 24 * 3600 + 900, 12)])
        row = build([data], start)[0][0]
        self.assertEqual(row["before"], 3)
        self.assertEqual(row["after"], 5)
        self.assertEqual(row["remaining"], 8)
        self.assertEqual(row["kwh"], 8)
        self.assertEqual(row["current"], 4)


if __name__ == "__main__":
    unittest.main()
