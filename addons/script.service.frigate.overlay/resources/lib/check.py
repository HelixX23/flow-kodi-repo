# -*- coding: utf-8 -*-
"""„Verbindung testen“: zeigt, an welcher Stelle es hakt und was hilft."""
import xbmcgui

from . import diagnosis, kodi
from .client import FrigateError

COLORS = {diagnosis.OK: 'FF43A047', diagnosis.WARN: 'FFFFA000', diagnosis.FAIL: 'FFE53935'}
VERDICTS = {diagnosis.OK: 30890, diagnosis.WARN: 30891, diagnosis.FAIL: 30892}
# Bei diesen Fehlern stimmt die Verbindung, eine Prüfung würde nichts finden
CONNECTED = (FrigateError.NOT_FOUND, FrigateError.FORBIDDEN)


def complain(error):
    """Meldet einen Fehler und bietet an, die Ursache zu suchen."""
    name, message = kodi.addon().getAddonInfo('name'), kodi.error_text(error)
    if error.reason in CONNECTED:
        xbmcgui.Dialog().ok(name, message)
    elif xbmcgui.Dialog().yesno(name, message, kodi.text(30897), kodi.text(30896)):
        show()


def show():
    settings = kodi.Settings()
    if not settings.url:
        xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'),
                            kodi.text(30421 if not settings.url_valid else 30420))
        return
    progress = xbmcgui.DialogProgress()
    progress.create(kodi.text(30114), kodi.text(30423))

    def announce(topic):
        done = diagnosis.TOPICS.index(topic)
        progress.update(100 * done // len(diagnosis.TOPICS),
                        kodi.text(30895).format(_say((topic,))))
        return not progress.iscanceled()

    try:
        inquiry = diagnosis.Diagnosis(settings, announce)
        steps = inquiry.run()
        canceled = progress.iscanceled()
    finally:
        progress.close()
    for step in steps:
        kodi.log('Verbindungstest: {} {} {} {}'.format(
            step.topic, step.state, step.findings, step.detail))
    if not canceled:
        xbmcgui.Dialog().textviewer(kodi.text(30114), '\n'.join(
            _lines(settings.url, steps, inquiry.left)))


def _say(finding):
    return kodi.text(diagnosis.TEXTS[finding[0]]).format(*finding[1:])


def _lines(address, steps, left):
    state = diagnosis.verdict(steps)
    # Ein Fehler steht immer im letzten Schritt
    title = kodi.text(VERDICTS[state]).format(_say((steps[-1].topic,)))
    lines = ['[B][COLOR {}]{}[/COLOR][/B]'.format(COLORS[state], title),
             address, '']
    for step in steps:
        findings = [_say(finding) for finding in step.findings]
        lines.append('[COLOR {}]●[/COLOR]  [B]{}:[/B]  {}'.format(
            COLORS[step.state], _say((step.topic,)), findings[0]))
        lines += findings[1:]
        lines += ['[I]{}[/I]'.format(kodi.text(30893).format(_say(tip)))
                  for tip in step.tips]
        if step.state != diagnosis.OK:
            lines.append('')
    if left:
        lines.append('[COLOR FF9E9E9E]{}[/COLOR]'.format(
            kodi.text(30894).format(', '.join(_say((topic,)) for topic in left))))
    return lines
