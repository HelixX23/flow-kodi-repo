"""Integration checks with a Kodi façade and a synthetic Solcast server."""
import ast
import datetime
import importlib.util
import json
import math
from pathlib import Path
import queue
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
import zlib

from . import ADDON
from solcast_resources.lib import solar_api
from solcast_resources.lib.dashboard import render
from solcast_resources.lib.solar_model import build


def load_script(name):
    spec = importlib.util.spec_from_file_location("solcast_" + name, ADDON / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(data, width=1920, height=1080):
    assert data.startswith(b'\x89PNG\r\n\x1a\n')
    offset = 8
    while offset < len(data):
        n = struct.unpack('>I', data[offset:offset+4])[0]
        chunk = data[offset+4:offset+8+n]
        assert zlib.crc32(chunk) == struct.unpack('>I', data[offset+8+n:offset+12+n])[0]
        offset += 12+n
        if chunk[:4] == b'IHDR':
            assert struct.unpack('>IIBBBBB', chunk[4:]) == (width,height,8,6,0,0,0)
        elif chunk[:4] == b'IDAT':
            rows = zlib.decompress(chunk[4:])
            stride = width*4+1
            assert len(rows)==stride*height and not any(rows[::stride])
            assert any(rows[::43])
    assert chunk == b'IEND'


class Settings:
    def __init__(self):
        self.data = {x.get('id'):x.findtext('default') for x in
                     ET.parse(ADDON/'resources/settings.xml').iter('setting')}

    def getString(self, key):
        return self.data[key]

    def getBool(self, key):
        return self.data[key] == 'true'

    def getInt(self, key):
        return int(self.data[key])

    def enable(self):
        self.data.update(api_key='my-test-key', site1='x-southeast', site2='y-southwest')


class Window:
    def __init__(self, path, root, skin, res):
        self.ids = {}
        self.xml = ET.parse(Path(root)/'resources'/'skins'/skin/res/path)
        for tag in self.xml.iter('control'):
            if tag.get('type')=='image':
                self.ids[int(tag.get('id'))] = self
        self.closed = False
        self.changes = []

    def getControl(self, control):
        return self.ids[control]

    def setImage(self, file, cache):
        assert not cache and Path(file).is_file()
        if file.endswith('.png'):
            self.changes.append(Path(file).read_bytes())

    def show(self):
        self.onInit()

    def close(self):
        self.closed = True


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Settings()
        self.addon, self.dialog, self.home = Mock(), Mock(), Mock()
        self.properties = {}
        self.home.setProperty.side_effect = self.properties.__setitem__
        self.home.clearProperty.side_effect = lambda name: self.properties.pop(name, None)
        self.home.getProperty.side_effect = lambda name: self.properties.get(name, "")
        self.addon.getSettings.return_value = self.config
        self.addon.getAddonInfo.side_effect = dict(path=str(ADDON), profile=temp.name).__getitem__
        self.gui = types.SimpleNamespace(WindowXMLDialog=Window, Window=lambda _:self.home,
                                         Dialog=lambda:self.dialog)
        self.monitor = Mock()
        self.monitor.abortRequested.return_value = False
        self.monitor.waitForAbort.return_value = True
        self.xbmc = types.SimpleNamespace(log=Mock(), LOGERROR=4, Monitor=lambda:self.monitor)
        libs = dict(xbmc=self.xbmc, xbmcgui=self.gui,
                    xbmcvfs=types.SimpleNamespace(translatePath=str),
                    xbmcaddon=types.SimpleNamespace(Addon=lambda:self.addon))
        # Kodi normally runs each add-on in its own interpreter.
        libs.update({name[len("solcast_"):]: module for name, module in sys.modules.items()
                     if name == "solcast_resources" or name.startswith("solcast_resources.")})
        self.modules = patch.dict(sys.modules, libs)
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.app = load_script('default')
        self.svc = load_script('service')
        # A fixed local late morning, with full past/future coverage for both sites.
        self.now = int(datetime.datetime(2026, 4, 21, 11, 30).timestamp())
        clock = patch.object(time,'time',return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.calls = []
        network = patch.object(solar_api.http.client, 'HTTPSConnection', self.connect)
        network.start()
        self.addCleanup(network.stop)

    def connect(self, host, timeout, context):
        assert host=='api.solcast.com.au' and context.check_hostname and 0<timeout<=15
        conn = Mock()
        def request(method, path, headers):
            assert method=='GET' and 'my-test-key' not in path
            assert headers['Authorization']=='Bearer my-test-key'
            self.calls.append(path)
            if path == '/rooftop_sites?format=json':
                reply = conn.getresponse.return_value
                reply.status = 200
                reply.read.return_value = json.dumps({"sites": self.site_rows}).encode()
                return
            history = 'estimated_actuals' in path
            key = 'estimated_actuals' if history else 'forecasts'
            series = []
            for slot in (range(-47,1) if history else range(1,337)):
                end = self.now - self.now%1800 + slot*1800
                dt = datetime.datetime.fromtimestamp(end,datetime.timezone.utc)
                local = datetime.datetime.fromtimestamp(end-900)
                h = local.hour + local.minute/60
                sun = max(0, math.sin((h-(6 if 'x-southeast' in path else 8))*math.pi/12))
                series.append(dict(period_end=dt.strftime('%Y-%m-%dT%H:%M:%S.0000000Z'),
                                   period='PT30M',pv_estimate=round(sun*3.2,3)))
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = json.dumps({key:series}).encode()
        conn.request.side_effect = request
        return conn

    def dashboard(self):
        config = self.app.Config()
        w = self.app.SolarWindow("script-solcast.xml", config.path, "Default", "1080i")
        w.events = queue.Queue()
        dash = self.app.Dashboard(w, config)
        w.show()
        dash.handle(w.events.get_nowait())
        dash.poll()
        if dash.worker:
            dash.worker.join()
            dash.poll()
        return dash

    def test_auto_service_and_controller_share_quota_and_data(self):
        self.config.enable()
        self.svc.main()
        self.xbmc.log.assert_not_called()
        self.assertEqual(len(self.calls), 4)
        dash = self.dashboard()
        self.assertEqual(dash.info['used'], 4)
        self.assertIsNotNone(dash.week[0][0]['kwh'])
        self.assertEqual(dash.info['updated'],self.now)
        self.assertAlmostEqual(dash.week[0][0]['kwh'],sum(t['kwh'] for t in dash.week[0][1:]))
        self.assertNotIn('my-test-key',str(self.home.mock_calls))
        self.assertNotIn('x-southeast',str(self.home.mock_calls))
        for roof in range(3):
            for day in range(7):
                self.assertEqual((dash.roof,dash.day),(roof,day))
                dash.draw()
                validate(dash.window.changes[-1])
                dash.handle(2)
                dash.poll()
            dash.handle(4)
        self.assertEqual(len(set(dash.window.changes)),21)
        self.assertEqual(len(self.calls),4)
        self.assertEqual(len(list(Path(dash.views).glob('*.png'))),4)
        dash.handle(92)
        self.assertTrue(dash.exit)
        self.svc.main()
        self.assertEqual(len(self.calls),4)

    def test_first_run_and_menu(self):
        self.addon.openSettings.side_effect = self.config.enable
        self.config.data['automatic']='false'
        self.app.main()
        self.addon.openSettings.assert_called_once()
        self.assertFalse(self.calls)
        dash = self.dashboard()
        dash.draw()
        validate(dash.window.changes[-1])
        self.dialog.select.return_value = 0
        dash.handle(7)
        self.assertIn("10 Anfragen",self.dialog.textviewer.call_args.args[1])
        self.dialog.select.return_value = 1
        self.dialog.yesno.return_value = False
        dash.handle(7)
        self.assertFalse(self.calls)
        self.dialog.yesno.return_value = True
        dash.handle(7)
        dash.worker.join()
        dash.poll()
        self.assertEqual(dash.info['used'],2)
        self.assertEqual(self.properties['Solcast.RefreshPanel'], '1')
        self.assertIsNone(dash.week[0][0]['kwh'])
        self.assertGreater(dash.week[0][0]['remaining'],0)
        self.config.data.update(limit='2', name1='Dach mit einem sehr langen Namen')
        self.addon.openSettings.side_effect = None
        dash.settings()
        dash.poll()
        dash.draw()
        validate(dash.window.changes[-1])
        dash.handle(7)
        self.assertEqual(len(self.calls),2)
        self.assertIn("2 Anfragen",self.dialog.ok.call_args.args[1])
        self.assertIn("Dach mit",dash.config.names[0])

    def test_service_panel_and_dashboard_wake(self):
        self.config.enable()
        frames = []
        def wait(seconds):
            path = Path(self.properties["Solcast.Panel"])
            validate(path.read_bytes(), 1680, 256)
            frames.append(path)
            self.assertTrue(self.properties["Solcast.TodayKWh"])
            if len(frames) == 1:
                self.config.data["name1"] = "Dach Ost"
                self.app.refresh_panel(settings_changed=True)
                self.assertNotIn("Solcast.Panel", self.properties)
                return False
            return True

        self.monitor.waitForAbort.side_effect = wait
        with patch.object(solar_api, "refresh", wraps=solar_api.refresh) as refresh:
            self.svc.main()
            self.assertEqual([c.kwargs["mode"] for c in refresh.call_args_list], ["auto", "read"])
        self.assertEqual(len(set(frames)), 2)
        self.assertEqual(len(self.calls), 4)
        self.assertNotIn("Solcast.Panel", self.properties)
        self.assertNotIn("Solcast.TodayKWh", self.properties)

    def test_panel_cache_rotation_and_empty_results(self):
        self.config.enable()
        self.config.data["site2"] = ""
        cfg = self.svc.Config()
        panel = self.svc.HomePanel()
        info = cfg.refresh("manual")
        # A partial day after the initial forecast can already drive the strip.
        week = build(info["series"], self.now)
        self.assertIsNone(week[0][0]["kwh"])
        panel.update(cfg, info, week, self.now)
        first = Path(self.properties["Solcast.Panel"])
        validate(first.read_bytes(), 1680, 256)
        panel.update(cfg, info, week, self.now+60)
        self.assertEqual(str(first), self.properties["Solcast.Panel"])
        for i in range(1, 6):
            stamp = self.now + i*300
            panel.update(cfg, info, build(info["series"], stamp), stamp)
        self.assertNotEqual(str(first), self.properties["Solcast.Panel"])
        self.assertEqual(len(list(first.parent.glob("*.png"))), 4)
        self.assertFalse(list(first.parent.glob("*.new")))
        panel.update(cfg, info, build([[]], self.now), self.now)
        self.assertNotIn("Solcast.Panel", self.properties)
        self.assertEqual(len(self.calls), 1)

    def test_panel_failure_preserves_aggregate_fields(self):
        self.config.enable()
        self.properties["Solcast.Panel"] = "outdated.png"
        # Fail the first write, then let the same running service recover.
        directory = Path(self.svc.Config().profile) / "home"
        directory.touch()

        def wait(seconds):
            self.assertTrue(self.properties["Solcast.TodayKWh"])
            if directory.is_file():
                self.assertNotIn("Solcast.Panel", self.properties)
                directory.unlink()
                self.app.refresh_panel()
                return False
            validate(Path(self.properties["Solcast.Panel"]).read_bytes(), 1680, 256)
            return True

        self.monitor.waitForAbort.side_effect = wait
        self.svc.main()
        self.xbmc.log.assert_called_once()
        self.assertNotIn(str(directory), str(self.xbmc.log.mock_calls))
        self.assertEqual(len(self.calls), 4)

    def test_paused_settings_and_missing_config(self):
        self.app.main()
        self.svc.main()
        self.assertFalse(self.calls)
        self.config.enable()
        self.config.data.update(limit='0', site2='')
        dash = self.dashboard()
        self.svc.main()
        for action in (1,3,7,4,2):
            dash.handle(action)
        self.assertEqual((dash.day,dash.roof),(0,0))
        dash.draw()
        validate(dash.window.changes[-1])
        self.assertFalse(self.calls)
        self.assertEqual(dash.info['limit'],0)

    def test_partial_inputs_and_extremes(self):
        for power in (0,0.02,9.5,35.6):
            series=[[(self.now+i*1800, power if i%2 else 0) for i in range(-23,26)]]
            info={'limit':10,'used':10,'updated':self.now-3*86400}
            validate(render(build(series,self.now),['Äußeres Dach • Nord'],0,0,self.now,info))
            series.append([])
            validate(render(build(series,self.now),['Südost','Südwest'],0,0,self.now,info,
                            'Langer Fehlertext '*18))

    def key_only(self):
        self.config.data["api_key"] = "my-test-key"
        self.site_rows = [dict(resource_id="y-southwest", azimuth=135),
                          dict(resource_id="example", tags=["-solcast-sample-site"]),
                          dict(resource_id="x-southeast", azimuth=-135)]

    def test_key_only_first_run_dashboard_then_service(self):
        self.addon.openSettings.side_effect = self.key_only
        self.app.main()
        dash = self.dashboard()
        self.assertEqual(self.calls[0], '/rooftop_sites?format=json')
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(dash.info['used'], 4)
        self.assertEqual(dash.config.names, ['Südost', 'Südwest'])
        self.assertIn('x-southeast', self.calls[1])
        self.assertIn('y-southwest', self.calls[2])
        self.assertNotIn('example', str(self.calls))
        self.assertNotIn('my-test-key', str(self.calls))
        self.assertNotIn('x-southeast', str(dash.info))
        self.assertIsNotNone(dash.week[0][0]['kwh'])
        for r in range(3):
            self.assertEqual(dash.roof, r)
            dash.draw()
            validate(dash.window.changes[-1])
            dash.handle(4)
        self.config.data['name1'] = "Garage"
        self.svc.main()
        self.xbmc.log.assert_not_called()
        dash = self.dashboard()
        self.assertEqual(dash.config.names, ['Garage', 'Südwest'])
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(self.config.data['site1'], '')
        self.assertEqual(self.config.data['site2'], '')

    def test_key_only_service_first_and_panel(self):
        self.key_only()
        def wait(seconds):
            validate(Path(self.properties['Solcast.Panel']).read_bytes(), 1680, 256)
            self.assertEqual(self.properties['Solcast.Used'], '4')
            return True
        self.monitor.waitForAbort.side_effect = wait
        self.svc.main()
        self.xbmc.log.assert_not_called()
        self.assertEqual(self.dashboard().config.names, ['Südost','Südwest'])
        self.assertEqual(len(self.calls),5)

    def test_manual_mode_key_only_and_rescan_after_removing_site(self):
        self.key_only()
        self.config.data['automatic'] = 'false'
        self.svc.main()
        dash = self.dashboard()
        self.assertFalse(self.calls)
        dash.draw()
        self.dialog.yesno.return_value = True
        dash.manual()
        dash.worker.join()
        dash.poll()
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(dash.info['used'], 2)
        dash.handle(3)
        self.assertEqual(dash.roof, 2)
        self.site_rows = self.site_rows[:1]
        self.dialog.select.return_value = 3
        dash.handle(7)
        dash.worker.join()
        dash.poll()
        self.assertEqual(self.calls[-1], '/rooftop_sites?format=json')
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(dash.info['used'], 2)
        self.assertEqual(dash.roof, 0)
        self.assertEqual(dash.config.names, ['Südwest'])
        self.assertIsNone(dash.week[0][0]['kwh'])
        dash.draw()
        validate(dash.window.changes[-1])
        self.dialog.notification.assert_called_once()

    def test_no_discovery_if_paused_or_manual(self):
        self.key_only()
        self.config.data['limit'] = '0'
        self.svc.main()
        dash = self.dashboard()
        dash.scan()
        self.assertFalse(self.calls)
        self.config.data['limit'] = '10'
        self.config.enable()
        dash = self.dashboard()
        self.assertEqual(len(self.calls), 4)
        self.assertFalse(any(path == '/rooftop_sites?format=json' for path in self.calls))
        dash.scan()
        self.assertEqual(self.config.data['site1'], 'x-southeast')
        self.assertEqual(len(self.calls), 4)

    def test_metadata(self):
        manifest=ET.parse(ADDON/'addon.xml').getroot()
        self.assertEqual(manifest.get('id'),ADDON.name)
        for file in ADDON.rglob('*.py'):
            ast.parse(file.read_text(encoding="utf-8"), feature_version=(3,8))
        for file in ADDON.rglob('*.xml'):
            ET.parse(file)
        for tag in manifest.findall('extension'):
            if 'library' in tag.attrib:
                self.assertTrue((ADDON/tag.attrib['library']).is_file())
            for asset in tag.findall('assets/*'):
                self.assertTrue((ADDON/asset.text).is_file(),asset.text)


if __name__ == '__main__':
    unittest.main()
