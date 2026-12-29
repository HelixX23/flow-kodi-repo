"""Offline checks for site metadata and per-request diagnostics."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sqlite3
import ssl
import tempfile
import unittest
from unittest.mock import Mock, patch

from solcast_resources.lib import solar_api as api


KEY = "test-key-not-for-display"
ROOFS = ["east-roof-1234", "west-roof-5678"]
LIST = {"sites": [
    dict(resource_id=ROOFS[1], name="Garage", azimuth=135, latitude=51.123456),
    dict(resource_id=ROOFS[0], name="Haus", azimuth=-132.5, tags=["private-tag"])],
    "api_key": KEY}


def reply(status, body=None):
    response = Mock(status=status)
    response.read.return_value = json.dumps(body).encode()
    return response


class Diagnostics(unittest.TestCase):
    def setUp(self):
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        self.path = Path(profile.name)
        self.db = self.path / "solcast.sqlite3"
        self.now = int(datetime(2026, 6, 15, 12).timestamp())
        network = patch.object(api.http.client, "HTTPSConnection")
        self.response = network.start().return_value.getresponse
        self.addCleanup(network.stop)

    def pull(self, mode="read", key=KEY):
        return api.refresh(self.path, key, None, now=self.now, mode=mode)

    def power(self, kind=api.FORECAST):
        end = self.now - self.now % api.STEP + (api.STEP if kind == api.FORECAST else 0)
        stamp = datetime.fromtimestamp(end, timezone.utc).isoformat()
        return reply(200, {kind: [dict(period_end=stamp, pv_estimate=1.5)]})

    def test_network_causes_are_distinct_and_never_echo_exceptions(self):
        for error, hint in [(socket.timeout, "Zeitüberschreitung"), (socket.gaierror, "DNS"),
                            (ssl.SSLCertVerificationError, "Zertifikat"), (ssl.SSLError, "TLS")]:
            with self.subTest(error=error):
                self.response.side_effect = error(KEY)
                out = self.pull("scan")
                self.assertIn(hint, out["scan"]["error"])
                self.assertEqual(self.pull()["scan"], out["scan"])
                self.assertEqual(out["used"], 0)
                self.assertNotIn(KEY, str(out))
        self.assertNotIn(KEY.encode(), self.db.read_bytes())

    def test_rescan_failure_keeps_assignment_quota_and_last_success(self):
        rejected = reply(401, {"message": KEY})
        self.response.side_effect = [reply(200, LIST), self.power(), self.power(), rejected,
                                     reply(200, LIST)]
        good = self.pull("manual")
        self.assertEqual(good["detected"], ["Südost", "Südwest"])
        self.assertEqual(good["suffixes"], ["…1234", "…5678"])
        self.assertEqual([s["name"] for s in good["site_details"]], ["Haus", "Garage"])
        self.assertEqual([s["azimuth"] for s in good["site_details"]], [-132.5, 135])
        self.now += 60
        failed = self.pull("scan")
        self.assertFalse(failed["scan_ok"])
        cached = self.pull()
        for field in ("series", "site_details", "detected", "checks"):
            self.assertEqual(cached[field], good[field])
        self.assertEqual(cached["used"], 2)
        self.assertEqual(cached["scan"]["success"], self.now - 60)
        self.assertEqual(cached["scan"]["at"], self.now)
        self.assertEqual(cached["scan"]["status"], 401)
        self.assertIn("Schlüssel", cached["scan"]["error"])
        rejected.read.assert_not_called()
        self.assertEqual(self.response.call_count, 4)
        self.assertFalse(self.pull("scan")["scan"]["error"])
        raw = self.db.read_bytes()
        for token in (KEY, "51.123456", "private-tag"):
            self.assertNotIn(token.encode(), raw)
            self.assertNotIn(token, str(cached))
        for rid in ROOFS:
            self.assertNotIn(rid, str(cached))

    def test_error_belongs_to_exact_site_and_endpoint(self):
        self.response.side_effect = [reply(200, LIST), self.power(), self.power(),
                                     self.power(api.HISTORY), reply(503),
                                     self.power(), reply(403)]
        initial = self.pull("auto")
        east, west = initial["checks"]
        self.assertEqual(east[api.HISTORY]["status"], 200)
        self.assertEqual(west[api.HISTORY]["status"], 503)
        self.assertEqual(west[api.FORECAST]["status"], 200)
        self.now += 60
        self.pull("manual")
        cached = self.pull()
        self.assertEqual(cached["used"], 6)
        east, west = cached["checks"]
        self.assertEqual(east[api.FORECAST]["success"], self.now)
        self.assertEqual(west[api.FORECAST]["success"], self.now - 60)
        self.assertEqual(west[api.FORECAST]["status"], 403)
        self.assertIn("Berechtigung", west[api.FORECAST]["error"])
        self.assertEqual(west[api.HISTORY]["status"], 503)
        self.assertTrue(cached["invalid"])
        self.assertEqual(cached["series"], initial["series"])
        other = self.pull(key="new-key")
        self.assertFalse(other["scan"])
        self.assertFalse(other["detected"])
        self.assertFalse(other.get("checks"))
        self.assertNotIn("Garage", str(other))
        self.assertEqual(other["used"], 6)

    def test_429_blocks_repeat_scan_without_touching_local_quota(self):
        self.response.return_value = reply(429)
        failed = self.pull("scan")
        self.assertEqual(failed["scan"]["status"], 429)
        self.assertEqual(self.pull("scan")["scan"], failed["scan"])
        self.assertEqual(self.pull("manual")["used"], 0)
        self.response.assert_called_once()

    def test_plan_limit_on_forecast_blocks_even_scans_until_utc_reset(self):
        self.response.side_effect = [reply(200, LIST), reply(402), reply(200, LIST)]
        failed = self.pull("manual")
        self.assertIn("Tariflimit", failed["error"])
        self.assertEqual(failed["checks"][0][api.FORECAST]["status"], 402)
        self.now += api.STEP
        self.assertEqual(self.pull("manual")["used"], 1)
        self.assertIn("Tariflimit", self.pull("scan")["error"])
        self.assertEqual(self.response.call_count, 2)
        self.now = (self.now // api.DAY + 1) * api.DAY + 60
        self.assertTrue(self.pull("scan")["scan_ok"])
        self.assertFalse(self.pull()["error"])
        self.assertEqual(self.pull()["used"], 0)

    def test_plan_limit_on_discovery_also_pauses_automatic_requests(self):
        self.response.return_value = reply(402)
        self.assertIn("Tariflimit", self.pull("scan")["error"])
        self.now += 2 * api.STEP
        self.assertEqual(self.pull("auto")["scan"]["status"], 402)
        self.assertEqual(self.pull("manual")["used"], 0)
        self.response.assert_called_once()

    def test_old_forecast_success_timestamp_survives_first_error_after_upgrade(self):
        self.response.side_effect = [reply(200, LIST), self.power(), self.power(), reply(503)]
        good = self.pull("manual")
        with closing(sqlite3.connect(self.db)) as db, api._transaction(db) as state:
            for item in state["cache"]:
                item.pop("checks")
        self.now += 60
        info = self.pull("manual")
        self.assertEqual(info["checks"][0][api.FORECAST]["success"], good["updated"])
        self.assertEqual(info["series"], good["series"])

    def test_old_rows_remain_usable_until_an_explicit_rescan(self):
        self.response.side_effect = [reply(200, LIST), reply(200, LIST)]
        self.pull("scan")
        with closing(sqlite3.connect(self.db)) as db, api._transaction(db) as state:
            directory = state["directory"]
            state["directory"] = {key: directory[key] for key in ("account", "rows")}
        old = self.pull()
        self.assertEqual(old["detected"], ["Südost", "Südwest"])
        self.assertFalse(old["site_details"])
        self.assertFalse(old["scan"])
        self.response.assert_called_once()
        self.assertEqual(self.pull("scan")["site_details"][0]["azimuth"], -132.5)
