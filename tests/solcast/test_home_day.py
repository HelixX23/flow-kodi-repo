"""Local sunset selection, including regional Kodi clock and date formats."""
from datetime import datetime, timedelta, timezone
import unittest

from solcast_resources.lib.home_day import panel_day


EVENING = datetime(2026, 12, 29, 16, 23)
ACTIVE = {"peak": 2.5, "remaining": 0.1}
FINISHED = {"peak": 2.5, "remaining": 0.0}


class HomeDayTest(unittest.TestCase):
    def test_weather_takes_precedence_over_the_last_productive_interval(self):
        for sunset in ("16:23", "16:23:00", "16.23 Uhr", " 4:23 pm ", "04:23PM", "4:23\u202fPM"):
            with self.subTest(sunset=sunset):
                self.assertEqual(panel_day(EVENING - timedelta(minutes=1), FINISHED, sunset), 0)
                self.assertEqual(panel_day(EVENING, ACTIVE, sunset), 1)
                self.assertEqual(panel_day(EVENING.replace(hour=23), ACTIVE, sunset), 1)
                self.assertEqual(panel_day(datetime(2026, 12, 30), FINISHED, sunset), 0)

    def test_weather_update_date_is_local_and_optional(self):
        stamp = EVENING.astimezone(timezone.utc)
        for current in ("", "15:45", "15:45  29-12-2026", "12/29/2026", "2026-12-29",
                        stamp.isoformat(), stamp.isoformat().replace("+00:00", "Z")):
            self.assertEqual(panel_day(EVENING, ACTIVE, "16:21", current), 1)
        for stale in ("2026-12-28", "28.12.2026 15:45", "12-28-2026",
                      (stamp - timedelta(days=1)).isoformat()):
            self.assertEqual(panel_day(EVENING, ACTIVE, "16:21", stale), 0)

    def test_no_sunset_uses_completed_generation_or_the_skin_evening_time(self):
        for sunset in (None, "", "N/A", "00:00", "--:--", "25:00", "16:75", "17:32 PM"):
            with self.subTest(sunset=sunset):
                self.assertEqual(panel_day(EVENING, FINISHED, sunset), 1)
                self.assertEqual(panel_day(EVENING, ACTIVE, sunset), 0)
                self.assertEqual(panel_day(EVENING.replace(hour=9), FINISHED, sunset), 0)
        for empty in ({"peak": 0, "remaining": 0}, {"peak": 1, "remaining": None}):
            self.assertEqual(panel_day(EVENING, empty, ""), 0)
            self.assertEqual(panel_day(EVENING.replace(hour=20), empty, ""), 1)
        self.assertEqual(panel_day(EVENING.replace(hour=21), ACTIVE, ""), 0)
