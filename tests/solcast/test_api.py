"""Offline tests for Solcast wire format, cache, daylight planner and UTC quota."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from solcast_resources.lib import solar_api as api

KEY = 'fake-bearer-12345'
ROOFS = ['rooftop-southeast', 'rooftop-southwest']
START = 1781481600  # 2026-06-15 00:00 UTC
HOUR = 3600


@contextmanager
def timezone(zone):
    if not hasattr(time, 'tzset'):
        raise unittest.SkipTest('tzset required')
    old = os.environ.get('TZ')
    try:
        os.environ['TZ'] = zone
        time.tzset()
        yield
    finally:
        if old is None:
            del os.environ['TZ']
        else:
            os.environ['TZ'] = old
        time.tzset()


class Client(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.now = START + 10 * HOUR
        self.calls = []

    def data(self, key, site, kind):
        self.calls.append((self.now, site, kind))
        end = self.now - self.now % api.STEP
        offsets = range(-47, 1) if kind == api.HISTORY else range(1, 337)
        return {end + k * api.STEP: (1.0 if kind == api.HISTORY else 2.0) for k in offsets}

    def pull(self, key=KEY, sites=ROOFS, **kw):
        return api.refresh(self.path, key, sites, now=self.now, **kw)

    def test_wire_and_cache_privacy(self):
        row = dict(period_end='2026-06-15T10:30:00.0000000Z',
                   pv_estimate=3.123, period='PT30M')
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = json.dumps({'forecasts': [row]}).encode()
            out = self.pull(sites=ROOFS[:1], mode='manual')
            self.assertEqual(out['error'], '')
            self.assertEqual(out['series'], [[(self.now + api.STEP, 3.123)]])
            self.assertEqual(conn.call_args[0][0], 'api.solcast.com.au')
            args, kw = conn.return_value.request.call_args
            self.assertEqual(args, ('GET', '/rooftop_sites/' + ROOFS[0] +
                                    '/forecasts?format=json&hours=168'))
            self.assertEqual(kw['headers']['Authorization'], 'Bearer ' + KEY)
            self.assertTrue(conn.return_value.close.called)
        raw = (self.path / 'solcast.sqlite3').read_bytes()
        for value in (KEY,) + tuple(ROOFS):
            self.assertNotIn(value.encode(), raw)
            self.assertNotIn(value, str(out))

    def test_parsing_and_duplicates(self):
        def row(stamp='2026-06-15T10:30:00Z', power=2.2, period='PT30M'):
            return dict(period_end=stamp, pv_estimate=power, period=period)
        def parse(rows):
            return api._parse(json.dumps({'estimated_actuals': rows}), api.HISTORY)
        self.assertEqual(parse([row(), row('2026-06-15T12:30:00+02:00', 1.3)]),
                         {self.now + api.STEP: 1.3})
        for bad in [None, [], [row(power=float('nan'))], [row(power=-3)],
                    [row(period='PT60M')], [row(power=None)], [row(power=True)],
                    [row(), row('2026-06-15T10:29:00Z')], [row('not-a-timestamp')]]:
            with self.assertRaises(api._Failure):
                parse(bad)

    def test_inactive_and_invalid_configuration(self):
        with patch.object(api, '_fetch', side_effect=AssertionError('unexpected network')):
            self.assertEqual(self.pull(mode='read')['used'], 0)
            for args in [dict(key=''), dict(key='abc\r\nheader'), dict(sites=[]),
                         dict(sites=['one', 'ONE']), dict(sites=['bad/id']),
                         dict(sites=['a', 'b', 'c']), dict(limit=1)]:
                self.assertTrue(self.pull(**args)['error'], args)
            self.assertEqual(self.pull(limit=0)['used'], 0)
            self.assertEqual(self.pull(automatic=False)['next'], 0)
            self.assertTrue(self.pull(mode='manual', limit=0)['error'])

    def test_manual_automatic_off_restarts_and_changes(self):
        with patch.object(api, '_fetch', self.data):
            for expected in [2, 4, 6, 8, 10]:
                info = self.pull(mode='manual', automatic=False, limit=200)
                self.assertEqual(info['used'], expected)
                self.assertEqual(info['limit'], 10)
            self.assertTrue(self.pull(mode='manual', key='replacement')['error'])
            self.assertEqual(self.pull(mode='read', key='')['used'], 10)
            self.assertEqual(len(self.calls), 10)
            self.now = START + api.DAY
            self.assertEqual(self.pull(mode='read')['used'], 0)
            self.assertEqual(self.pull(mode='manual')['used'], 2)
            self.assertEqual(self.pull(mode='manual', limit=3)['used'], 2)
            self.assertEqual(self.pull(mode='manual', limit=3, sites=['solo'])['used'], 3)
            self.assertEqual(self.pull(mode='read', sites=['unrelated'])['series'], [[]])

    def test_daylight_planner_and_history(self):
        with timezone('Europe/Berlin'), patch.object(api, '_fetch', self.data):
            # Seed yesterday's cache, then run a full local day.
            self.now = START - 10 * HOUR
            self.pull(mode='manual')
            self.calls.clear()
            for hour in range(24):
                self.now = START + hour * HOUR
                out = self.pull()
                self.assertFalse(out['busy'])
                self.assertFalse(out['error'])
                self.assertGreater(out['next'], self.now)
                self.assertEqual(out['used'], len(self.calls))
            self.assertEqual([datetime.fromtimestamp(t).hour for t, _, _ in self.calls],
                             [6, 6, 9, 9, 12, 12, 15, 15, 18, 18])
            self.assertEqual([kind for _, _, kind in self.calls],
                             [api.FORECAST] * 8 + [api.HISTORY] * 2)
            self.assertEqual(out['updated'], START + 13 * HOUR)
            self.assertEqual(out['next'], START + 28 * HOUR)
            for series in out['series']:
                self.assertEqual(dict(series)[START + 14 * HOUR], 1)
                self.assertEqual(dict(series)[START + 17 * HOUR], 2)

    def test_cold_start_fills_history_and_preserves_elapsed_forecast(self):
        with timezone('UTC'), patch.object(api, '_fetch', self.data):
            info = self.pull()
            self.assertEqual(info['used'], 4)
            self.assertEqual(self.pull()['used'], 4)
            self.assertEqual(info['next'], START + 12 * HOUR)
            self.assertEqual(self.pull(mode='read')['series'], info['series'])
            self.now += 3 * HOUR
            out = self.pull()
            self.assertEqual(out['used'], 6)
            self.assertEqual(dict(out['series'][0])[START + 9 * HOUR], 1)
            self.assertEqual(dict(out['series'][0])[START + 11 * HOUR], 2)
            self.assertEqual(out['updated'], self.now)

    def test_single_site_manual_no_extra_history(self):
        with timezone('UTC'), patch.object(api, '_fetch', self.data):
            info = self.pull(sites=['one'], mode='manual', limit=1)
            self.assertEqual(info['used'], 1)
            self.assertEqual(len(info['series']), 1)
            self.assertEqual(self.calls, [(self.now, 'one', 'forecasts')])

    def test_busy_reader_and_concurrent_auto(self):
        entered, release = threading.Event(), threading.Event()
        def fetch(*args):
            entered.set()
            self.assertTrue(release.wait(5))
            return self.data(*args)
        with patch.object(api, '_fetch', fetch), ThreadPoolExecutor(max_workers=10) as pool:
            task = pool.submit(self.pull, history=False, limit=2)
            try:
                self.assertTrue(entered.wait(5))
                reads = list(pool.map(lambda i: self.pull(mode='manual' if i % 2 else 'auto',
                                                         limit=2), range(16)))
                self.assertTrue(all(r['used'] == 1 and r['busy'] for r in reads))
            finally:
                release.set()
            self.assertEqual(task.result()['used'], 2)
            self.assertEqual(self.pull(limit=2)['used'], 2)
            self.assertEqual(len(self.calls), 2)

    def test_quota_race(self):
        with patch.object(api, '_fetch', self.data), ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: self.pull(mode='manual', limit=5), range(30)))
            self.assertLessEqual(len(self.calls), 4)
            self.assertEqual(len(self.calls) % 2, 0)
            self.assertEqual(self.pull(mode='read')['used'], len(self.calls))

    def test_429_blocks_manual_and_settings_changes_until_utc(self):
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 429
            info = self.pull()
            self.assertEqual(info['used'], 1)
            self.assertIn('UTC', info['error'])
            self.now = START + api.DAY - 1
            self.assertIn('UTC', self.pull(mode='manual', key='other')['error'])
            self.assertEqual(conn.call_count, 1)
            self.now += 1
            self.assertEqual(self.pull(mode='manual')['used'], 1)
            self.assertEqual(conn.call_count, 2)

    def test_auth_failure_and_general_http_errors(self):
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 401
            info = self.pull()
            self.assertIn('Schlüssel', info['error'])
            self.now += 6 * HOUR
            self.assertEqual(self.pull()['used'], 1)
            self.now += api.DAY
            self.assertEqual(self.pull()['used'], 0)
            self.assertEqual(conn.call_count, 1)
            self.now -= api.DAY
            for i, status in enumerate([403, 404, 301, 500], 2):
                reply.status = status
                out = self.pull(mode='manual', key='corrected')
                self.assertTrue(out['error'])
                self.assertEqual(out['used'], i)
            self.assertFalse(reply.read.called)
            self.assertEqual(conn.call_count, 5)

    def test_bad_timestamps_never_replace_cached_data(self):
        with patch.object(api, '_fetch', self.data):
            cached = self.pull(mode='manual')
        self.now += HOUR
        bad = [{self.now - api.DAY: 1}, {self.now + api.DAY: 1},
               {self.now + api.STEP: 1, self.now + api.DAY * 21: 1}]
        for points in bad:
            with patch.object(api, '_fetch', return_value=points):
                info = self.pull(mode='manual')
                self.assertEqual(info['updated'], cached['updated'])
                self.assertEqual(info['series'], cached['series'])
                self.assertTrue(info['error'])
        with self.assertRaises(api._Failure):
            api._merge({'points': {}}, api.HISTORY, {self.now + api.DAY: 2}, self.now)

    def test_utc_reset_never_retries_rate_limited_server_immediately(self):
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            conn.return_value.getresponse.return_value.status = 429
            self.pull()
            self.now = START + api.DAY
            info = self.pull()
            self.assertEqual(info['used'], 0)
            self.assertEqual(info['next'], self.now + 60)
            self.assertFalse(info['error'])
            self.assertEqual(conn.call_count, 1)
            self.now += 60
            self.assertEqual(self.pull()['used'], 1)

    def test_manual_disable_auto_and_history_in_single_budget(self):
        with timezone('UTC'), patch.object(api, '_fetch', self.data):
            self.now = START + 6 * HOUR
            for h in [6, 9, 12, 15, 18]:
                self.now = START + h * HOUR
                self.pull(history=False)
            self.assertEqual([k for _, _, k in self.calls], [api.FORECAST] * 10)
            self.assertTrue(self.pull(mode='manual')['error'])

    def test_network_failure_and_bad_payload_retain_cache(self):
        with patch.object(api, '_fetch', self.data):
            cached = self.pull(mode='manual')
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            conn.return_value.request.side_effect = TimeoutError(KEY)
            self.now += 4 * HOUR
            error = self.pull(mode='manual')
            self.assertTrue(error['error'])
            self.assertNotIn(KEY, error['error'])
            self.assertEqual(error['series'], cached['series'])
            self.assertEqual(self.pull()['used'], 3)
            conn.return_value.request.side_effect = None
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'garbage'
            error = self.pull(mode='manual')
            self.assertTrue(error['error'])
            self.assertEqual(error['updated'], cached['updated'])
            self.assertEqual(error['series'], cached['series'])
            self.assertEqual(error['used'], 4)

    def test_discovery_concurrent_and_separate_from_forecast_budget(self):
        entered, release = threading.Event(), threading.Event()
        def request(key, path):
            self.assertEqual(path, "/rooftop_sites?format=json")
            entered.set()
            self.assertTrue(release.wait(5))
            return json.dumps({"sites": [{"resource_id": ROOFS[0], "azimuth": -135},
                                          {"resource_id": ROOFS[1], "azimuth": 135}]})
        with patch.object(api, "_request", side_effect=request) as lookup, \
                patch.object(api, "_fetch", self.data), ThreadPoolExecutor(max_workers=8) as pool:
            startup = pool.submit(self.pull, sites=None)
            try:
                self.assertTrue(entered.wait(5))
                reads = list(pool.map(lambda i: self.pull(sites=None), range(12)))
                self.assertTrue(all(r["busy"] and r["used"] == 0 for r in reads))
            finally:
                release.set()
            self.assertEqual(startup.result()["used"],4)
            self.assertEqual(self.pull(sites=None)["used"],4)
            self.assertEqual(lookup.call_count,1)
            self.assertEqual(len(self.calls),4)

    def test_discovery_handles_account_change_and_manual_cache_migration(self):
        raw = json.dumps({"sites": [{"resource_id": ROOFS[0], "azimuth": -135, "latitude": 51.123456,
                                     "tags": ["private-tower"], "api_key": KEY},
                                    {"resource_id": ROOFS[1], "azimuth": 135}]})
        with patch.object(api, "_request", return_value=raw) as lookup, patch.object(api, "_fetch",self.data):
            first = self.pull()
            after = self.pull(sites=None)
            self.assertEqual(lookup.call_count,1)
            self.assertEqual(after["series"], first["series"])
            self.assertEqual(after["used"], first["used"])
            self.assertEqual(after["detected"], ["Südost","Südwest"])
            self.assertNotIn(KEY,str(after))
            cached = (self.path/"solcast.sqlite3").read_bytes()
            for item in (KEY, '51.123456', 'private-tower'):
                self.assertNotIn(item.encode(),cached)
            other = self.pull(key="new-key",sites=None,mode="read")
            self.assertEqual(other["detected"],[])
            self.assertFalse(any(other["series"]))
            self.assertEqual(other["used"],4)
            lookup.return_value = json.dumps({"sites":[{"resource_id":"different","azimuth":90}]})
            self.assertEqual(self.pull(key="new-key",sites=None,mode="scan")["detected"],["West"])
            self.assertEqual(lookup.call_count,2)

    def test_empty_list_backoff_retry_and_bad_rescan(self):
        with patch.object(api,"_request",return_value='{"sites":[]}') as lookup:
            unavailable = self.pull(sites=None)
            self.assertEqual(unavailable["used"],0)
            self.assertIn("Keine eigene",unavailable["error"])
            self.now += api.DAY
            self.assertEqual(self.pull(sites=None)["error"],unavailable["error"])
            self.assertEqual(lookup.call_count,1)
            lookup.return_value = '{"sites":[{"resource_id":"one","azimuth":-90}]}'
            success = self.pull(sites=None,mode="scan")
            self.assertEqual(success["detected"],["Ost"])
            self.assertEqual(success["used"],0)
            lookup.return_value = 'bad-data'
            fail = self.pull(sites=None,mode="scan")
            self.assertTrue(fail["error"])
            self.assertFalse(fail["scan_ok"])
            self.assertEqual(fail["detected"],["Ost"])
            self.assertEqual(self.pull(sites=None,mode="read")["detected"],["Ost"])
            self.assertEqual(lookup.call_count,3)

    def test_list_auth_and_account_limit(self):
        with patch.object(api.http.client, 'HTTPSConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 401
            self.assertTrue(self.pull(sites=None)["error"])
            self.assertTrue(self.pull(sites=None)["error"])
            self.assertEqual(conn.call_count,1)
            reply.status = 429
            retry = self.pull(sites=None,mode="scan")
            self.assertEqual(retry["used"],0)
            self.assertIn('UTC',retry["error"])
            self.assertIn('UTC',self.pull(mode="manual")["error"])
            self.assertEqual(conn.call_count,2)
            self.assertFalse(reply.read.called)

    def test_discovery_validates_key_and_respects_budget(self):
        with patch.object(api,'_request') as lookup, patch.object(api, "_fetch",self.data):
            for bad in ["", "not a key", "bad\r\nvalue"]:
                self.assertTrue(self.pull(sites=None,key=bad)["error"])
            self.pull(sites=None,mode="scan",limit=0)
            self.pull(sites=None,mode="read")
            self.pull(sites=None,automatic=False)
            lookup.assert_not_called()
            lookup.return_value = json.dumps({"sites":[{"resource_id": rid} for rid in ROOFS]})
            info = self.pull(sites=None,limit=1)
            self.assertTrue(info["error"])
            self.assertEqual(info["used"],0)
            self.assertFalse(self.calls)
            self.assertEqual(self.pull(sites=None,limit=2)["used"],2)
            self.assertEqual(lookup.call_count,1)

    def test_two_roof_storage_failure_returns_one_placeholder(self):
        raw = json.dumps({"sites": [{"resource_id": rid} for rid in ROOFS]})
        with patch.object(api, "_request", return_value=raw), \
                patch.object(api, "_run", side_effect=api.sqlite3.OperationalError("locked")):
            out = self.pull(sites=None)
        self.assertTrue(out["error"])
        self.assertEqual(out["series"], [[]])
        self.assertFalse(out["next"])

    def test_transient_directory_error_backs_off(self):
        with patch.object(api, "_request", side_effect=api._Failure("offline")) as lookup:
            self.assertTrue(self.pull(sites=None)["error"])
            self.now += 60
            self.assertTrue(self.pull(sites=None)["error"])
            self.assertEqual(lookup.call_count, 1)
            self.now += api.STEP
            self.assertEqual(self.pull(sites=None)["used"], 0)
            self.assertEqual(lookup.call_count, 2)

    def test_broken_db_fails_closed(self):
        (self.path / 'solcast.sqlite3').write_bytes(b'broken state')
        with patch.object(api, '_fetch', self.data):
            info = self.pull()
            self.assertTrue(info['error'])
            self.assertFalse(self.calls)

    def test_key_only_resume_from_each_interruption(self):
        raw = json.dumps({"sites": [{"resource_id": rid} for rid in ROOFS]})
        expected = [(s, k) for k in (api.FORECAST, api.HISTORY) for s in ROOFS]
        for stop in range(5):
            with self.subTest(stop=stop), tempfile.TemporaryDirectory() as profile, \
                    patch.object(api, "_fetch", self.data), patch.object(api, "_request", return_value=raw) as lookup:
                self.calls.clear()
                cutoff = lambda: lookup.called and len(self.calls) >= stop
                api.refresh(profile, KEY, None, now=self.now, stopping=cutoff)
                self.assertEqual(len(self.calls),stop)
                result = api.refresh(profile, KEY, None, now=self.now+2)
                self.assertEqual([(site, kind) for _, site, kind in self.calls], expected)
                self.assertEqual(result["used"],4)
                self.assertEqual(lookup.call_count,1)

    def test_interrupted_pair_can_finish_with_one_request_left(self):
        with patch.object(api, "_fetch", self.data):
            self.pull(limit=2, stopping=lambda: len(self.calls) == 1)
            self.assertEqual(self.pull(limit=0)["used"],1)
            self.assertEqual(self.pull(limit=2, automatic=False)["used"],1)
            done = self.pull(limit=2)
            self.assertEqual([site for _,site,_ in self.calls],ROOFS)
            self.assertTrue(all(done['series']))
            self.assertEqual(done["used"],2)
            self.assertEqual(self.pull(limit=2)["used"],2)

    def test_interrupted_autostart_rechecks_settings(self):
        with patch.object(api, "_fetch", self.data):
            self.pull(stopping=lambda: len(self.calls) == 1)
            done = self.pull(history=False)
            self.assertEqual([kind for _,_,kind in self.calls],[api.FORECAST]*2)
            self.assertEqual(done["used"],2)

    def test_quit_between_two_requests(self):
        with patch.object(api, '_fetch', self.data):
            out = self.pull(stopping=lambda: bool(self.calls))
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(out['used'], 1)
            self.assertFalse(out['busy'])
            self.assertFalse(out['series'][1])


if __name__ == '__main__':
    unittest.main()
