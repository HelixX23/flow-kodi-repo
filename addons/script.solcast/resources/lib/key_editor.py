"""A short-lived local view for correcting individual characters with a remote."""
import queue
import time

import xbmc
import xbmcaddon
import xbmcgui

from .solar_api import _key_error

FIELD, PREVIOUS, NEXT = 410, 411, 412
INSERT, DELETE, UNDO, CANCEL, APPLY = range(420, 425)
TEXT, POSITION = 430, 431
BACK = (9, 10, 92, 101)
TIMEOUT = 90
TITLE = "Solcast · API-Schlüssel"


def _display(value, cursor):
    """Show at most 36 characters. Never interpret untrusted Kodi label markup."""
    part = value[cursor:cursor + 1]
    if not part:
        position = "Ende · OK zum Anhängen"
    else:
        kind = ("Großbuchstabe" if part.isupper() else "Kleinbuchstabe" if part.islower()
                else "Ziffer" if part.isdigit() else "Sonderzeichen")
        position = "Zeichen {} von {}  ·  {}".format(cursor + 1, len(value), kind)
    # Represent whitespace and other invalid characters by a visible placeholder.
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "._~+-=/") else "?" for c in value)
    start = max(0, min(cursor - 17, len(value) - 36))
    end = start + 36
    left = ("…" if start else "") + safe[start:cursor]
    right = safe[cursor + 1:end] + ("…" if end < len(value) else "")
    marker = safe[cursor:cursor + 1] or "+"
    return left + "[COLOR FFFFC45E][B]" + marker + "[/B][/COLOR]" + right, position


class Editor(xbmcgui.WindowXMLDialog):
    def onInit(self):
        self.events.put("init")

    def onClick(self, control_id):
        self.events.put(control_id)

    def onAction(self, action):
        code = action.getId()
        if code in BACK:
            self.events.put(CANCEL)
        elif code in (1, 2) and self.getFocusId() == FIELD:
            self.events.put(PREVIOUS if code == 1 else NEXT)
        elif code in (1, 2, 3, 4):
            self.events.put("focus")

    def edit(self, original, monitor, dialog):
        self.events = queue.Queue()
        value, cursor, undo = original, 0, []
        ready = False
        deadline = time.monotonic() + TIMEOUT
        try:
            self.show()
            while not monitor.abortRequested() and time.monotonic() < deadline:
                if self.events.empty():
                    if monitor.waitForAbort(.05):
                        break
                    continue
                event = self.events.get_nowait()
                deadline = time.monotonic() + TIMEOUT
                if event == CANCEL:
                    break
                if event == "init":
                    ready = True
                    self.setFocusId(FIELD)
                elif not ready:
                    continue
                elif event == PREVIOUS:
                    cursor = max(0, cursor - 1)
                elif event == NEXT:
                    cursor = min(len(value), cursor + 1)
                elif event in (FIELD, INSERT):
                    # Only new characters go through the system keyboard. A
                    # prefilled keyboard could announce its value to remotes.
                    self.getControl(TEXT).setLabel("")
                    replace = event == FIELD and cursor < len(value)
                    heading = "Zeichen ersetzen" if replace else "Zeichen einfügen"
                    chars = dialog.input(heading, "", xbmcgui.INPUT_ALPHANUM,
                                         autoclose=TIMEOUT * 1000)
                    if time.monotonic() >= deadline:
                        break
                    if chars:
                        if _key_error(chars) or len(value) + len(chars) - int(replace) > 256:
                            dialog.ok(TITLE, "Ungültige Eingabe. Übernimm die Zeichen aus dem Solcast Toolkit.")
                        else:
                            undo.append((value, cursor))
                            value = value[:cursor] + chars + value[cursor + int(replace):]
                            cursor += len(chars)
                    self.setFocusId(FIELD)
                elif event == DELETE and value:
                    undo.append((value, cursor))
                    cursor = min(cursor, len(value) - 1)
                    value = value[:cursor] + value[cursor + 1:]
                    self.setFocusId(FIELD)
                elif event == UNDO and undo:
                    value, cursor = undo.pop()
                    self.setFocusId(FIELD)
                elif event == APPLY:
                    if value == original:
                        break
                    problem = _key_error(value)
                    if not problem:
                        return value
                    self.getControl(TEXT).setLabel("")
                    dialog.ok(TITLE, problem + " Der gespeicherte Schlüssel bleibt erhalten.")
                # A child dialog can block the loop. Never redisplay the key
                # if the user left a keyboard or a warning open past the limit.
                if time.monotonic() >= deadline:
                    break
                label, position = _display(value, cursor)
                self.getControl(TEXT).setLabel(label)
                self.getControl(POSITION).setLabel(position)
                deadline = time.monotonic() + TIMEOUT
        finally:
            try:
                if ready:
                    self.getControl(TEXT).setLabel("")
            finally:
                self.close()
        return None


def edit_key(config, dialog):
    """Stage an edit in the active Kodi settings dialog. Its OK saves the change."""
    if not config.key:
        dialog.ok(TITLE, "Noch kein Schlüssel gespeichert. Öffne das Schlüsselfeld und wähle "
                  "auf der Kodi-Tastatur „Passwort anzeigen“. Speichere danach mit OK.")
        return
    if not dialog.yesno(TITLE, "Der gespeicherte Schlüssel wird auf dem Bildschirm sichtbar. "
                        "Achte darauf, dass niemand mitliest.", nolabel="Abbrechen", yeslabel="Anzeigen"):
        return
    editor = Editor("script-solcast-key.xml", config.path, "Default", "1080i")
    result = editor.edit(config.key, xbmc.Monitor(), dialog)
    if result is None:
        return
    # Addon.setSetting updates the open settings form. Settings.setString
    # would instead edit the separate settings instance of this script.
    if not xbmc.getCondVisibility("Window.IsActive(addonsettings)"):
        dialog.ok(TITLE, "Einstellungen geschlossen. Die Änderung wurde verworfen.")
        return
    xbmcaddon.Addon().setSetting("api_key", result)
    dialog.ok(TITLE, "Der Schlüssel ist wieder verdeckt. Speichere die Einstellungen mit OK.")
