"""Remote control events and the secret boundary of the local correction dialog."""
import http.client
import importlib
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from . import ADDON, RESOURCES
from .test_dashboard import Settings, load_script

KEY = "abc-123Z"
SKIN = RESOURCES / "skins" / "Default"
XML = SKIN / "1080i" / "script-solcast-key.xml"


class KeyboardWindow:
    def __init__(self, path, root, skin, res):
        assert Path(root) / "resources" / "skins" / skin / res / path == XML
        self.labels = {int(tag.get("id")): Mock() for tag in ET.parse(XML).iter("control")
                       if tag.get("type") == "label"}
        self.closed = False
        self.focus = None

    def getFocusId(self):
        return self.focus

    def setFocusId(self, focus):
        self.focus = focus

    def getControl(self, control):
        return self.labels[control]

    def show(self):
        self.onInit()

    def close(self):
        self.closed = True


class KeyEditor(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        self.settings = Settings()
        self.settings.data.update(api_key=KEY, limit="0", swap_sites="true")
        self.addon = Mock()
        self.addon.getSettings.return_value = self.settings
        self.addon.getAddonInfo.side_effect = dict(path=str(ADDON), profile=temp.name).__getitem__
        self.dialog, self.monitor = Mock(), Mock()
        self.monitor.abortRequested.return_value = False
        self.dialog.yesno.return_value = True
        self.xbmc = types.SimpleNamespace(getCondVisibility=Mock(return_value=True), log=Mock(),
                                          Monitor=lambda: self.monitor)
        self.gui = types.SimpleNamespace(WindowXMLDialog=KeyboardWindow, Dialog=lambda: self.dialog,
                                         Window=Mock(), INPUT_ALPHANUM=0)
        libs = dict(xbmc=self.xbmc, xbmcgui=self.gui,
                    xbmcvfs=types.SimpleNamespace(translatePath=str),
                    xbmcaddon=types.SimpleNamespace(Addon=lambda: self.addon))
        libs.update({n[len("solcast_"):]: m for n, m in sys.modules.items()
                     if n == "solcast_resources" or n.startswith("solcast_resources.")})
        modules = patch.dict(sys.modules, libs)
        modules.start()
        self.addCleanup(modules.stop)
        self.app = load_script("default")
        self.ui = importlib.import_module("resources.lib.key_editor")
        self.window = self.ui.Editor(XML.name, str(ADDON), "Default", "1080i")
        self.ui.Editor = Mock(return_value=self.window)
        network = patch.object(http.client, "HTTPSConnection")
        self.network = network.start()
        self.addCleanup(network.stop)

    def simulate(self, *events):
        pending = iter(events)
        def step(seconds):
            event = next(pending, None)
            if event is None:
                return True
            if callable(event):
                event()
            elif event < 400:
                self.window.onAction(types.SimpleNamespace(getId=lambda: event))
            else:
                self.window.onClick(event)
            return False
        self.monitor.waitForAbort.side_effect = step
        xml = ET.parse(RESOURCES / "settings.xml")
        command = xml.findtext(".//setting[@id='edit_key']/data")
        with patch.object(sys, "argv", command[len("RunScript("):-1].split(",")):
            self.app.main()
        self.network.assert_not_called()
        self.gui.Window.assert_not_called()
        self.xbmc.log.assert_not_called()
        self.assertNotIn(KEY, str(self.dialog.mock_calls))
        self.assertEqual(list(self.profile.iterdir()), [])
        if self.ui.Editor.called:
            self.assertTrue(self.window.closed)
            self.assertEqual(self.window.labels[430].setLabel.call_args.args[0], "")

    def test_confirm_then_correct_one_character_at_cursor(self):
        self.dialog.input.return_value = "Q"
        self.simulate(2, 2, 1, 410, 424)
        self.dialog.yesno.assert_called_once()
        self.dialog.input.assert_called_once_with("Zeichen ersetzen", "", 0, autoclose=90000)
        self.addon.setSetting.assert_called_once_with("api_key", "aQc-123Z")
        self.assertIn("OK", self.dialog.ok.call_args.args[1])
        self.assertIn("[B]b[/B]", str(self.window.labels[430].setLabel.mock_calls))
        self.assertEqual(self.settings.data["api_key"], KEY)

    def test_insert_delete_undo_and_append(self):
        self.settings.data["api_key"] = "ab"
        self.dialog.input.side_effect = ["-", "3"]
        self.simulate(412, 420, 421, 422, 412, 410, 424)
        self.addon.setSetting.assert_called_once_with("api_key", "a-b3")

    def test_cancel_after_edit_preserves_saved_key(self):
        self.dialog.input.return_value = "Z"
        self.simulate(410, 92)
        self.addon.setSetting.assert_not_called()

    def test_declined_reveal_never_opens_editor(self):
        self.dialog.yesno.return_value = False
        self.simulate()
        self.ui.Editor.assert_not_called()
        self.addon.setSetting.assert_not_called()

    def test_keyboard_cancel_and_unchanged_do_not_save(self):
        self.dialog.input.return_value = ""
        self.simulate(410, 424)
        self.addon.setSetting.assert_not_called()

    def test_empty_or_invalid_correction_never_overwrites_key(self):
        self.settings.data["api_key"] = "a"
        self.dialog.input.return_value = "bad value"
        self.simulate(410, 421, 424, 423)
        self.assertEqual(self.dialog.ok.call_count, 2)
        self.addon.setSetting.assert_not_called()

    def test_inactivity_erases_visible_text_and_discards_changes(self):
        with patch.object(time, "monotonic", return_value=0) as clock:
            def inactive():
                clock.return_value = 92
            self.simulate(421, inactive, 424)
        self.assertGreaterEqual(self.window.labels[430].setLabel.call_count, 3)
        self.addon.setSetting.assert_not_called()

    def test_idle_child_keyboard_cannot_reveal_key_again(self):
        with patch.object(time, "monotonic", return_value=0) as clock:
            def leave_keyboard(*args, **kwargs):
                clock.return_value = 100
                return ""
            self.dialog.input.side_effect = leave_keyboard
            self.simulate(410, 421, 424)
        visible = [call.args[0] for call in self.window.labels[430].setLabel.call_args_list
                   if call.args[0]]
        self.assertEqual(len(visible), 1)
        self.addon.setSetting.assert_not_called()

    def test_no_saved_key_explains_native_keyboard(self):
        self.settings.data["api_key"] = ""
        self.simulate()
        self.assertIn("Passwort anzeigen", self.dialog.ok.call_args.args[1])
        self.dialog.yesno.assert_not_called()
        self.ui.Editor.assert_not_called()
        self.addon.setSetting.assert_not_called()

    def test_error_does_not_log_or_echo_secret(self):
        self.dialog.input.side_effect = RuntimeError(KEY)
        self.simulate(410)
        self.dialog.ok.assert_called_once()
        self.addon.setSetting.assert_not_called()

    def test_closed_settings_cannot_be_overwritten(self):
        self.xbmc.getCondVisibility.side_effect = [True, False]
        self.simulate(421, 424)
        self.addon.setSetting.assert_not_called()

    def test_markup_is_inert_and_long_values_scroll_with_cursor(self):
        view = self.ui._display
        label, _ = view("$INFO[Window(Home)]", 1)
        self.assertNotIn("$INFO", label)
        self.assertNotIn("[Window", label)
        label, pos = view("a" * 170 + "Z", 170)
        self.assertIn("[B]Z[/B]", label)
        self.assertIn("171 von 171", pos)
        self.assertTrue(label.startswith("…"))

    def test_editor_assets_and_remote_navigation(self):
        xml = ET.parse(XML)
        buttons = {int(t.get("id")): t for t in xml.iter("control") if t.get("type") == "button"}
        self.assertEqual(set(buttons), {410, 411, 412, 420, 421, 422, 423, 424})
        self.assertEqual(xml.findtext("defaultcontrol"), "410")
        for button in buttons.values():
            for direction in ("onleft", "onright", "onup", "ondown"):
                self.assertIn(int(button.findtext(direction)), buttons)
        for tag in xml.iter():
            if tag.tag.startswith("texture"):
                self.assertTrue((SKIN / "media" / tag.text).is_file())
