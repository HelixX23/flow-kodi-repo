# -*- coding: utf-8 -*-
"""Dialoge, die etwas in Frigate schalten oder seinen Zustand zeigen."""
import xbmc
import xbmcgui

from . import check, dates, events, kodi, status, switches
from .client import FrigateError, camera_names

FEATURE_TEXTS = {
    'enabled': 30740, 'detect': 30741, 'recordings': 30742, 'snapshots': 30743,
    'audio': 30744, 'review_alerts': 30745, 'review_detections': 30746,
    'ptz_autotracker': 30747,
}
# Was das Ausschalten bedeutet, steht in der Rückfrage
WARNINGS = {'enabled': 30750, 'detect': 30751, 'recordings': 30752}

COLOR_GOOD, COLOR_BAD = 'FF43A047', 'FFE53935'
ALMOST_FULL = 95        # Prozent


def _name():
    return kodi.addon().getAddonInfo('name')


def _complain(message):
    xbmcgui.Dialog().ok(_name(), message)


def _settings():
    settings = kodi.Settings()
    if settings.url:
        return settings
    _complain(kodi.text(30421 if not settings.url_valid else 30420))
    return None


def _ask(work):
    """Fragt Frigate ab und zeigt dabei, dass etwas geschieht. None bei Fehlern."""
    progress = xbmcgui.DialogProgress()
    progress.create(_name(), kodi.text(30423))
    error = None
    try:
        return work()
    except FrigateError as problem:
        error = problem
        kodi.log('Abfrage: {}'.format(problem))
    except (OSError, ValueError) as problem:
        error = FrigateError(FrigateError.UNREACHABLE)
        kodi.log('Abfrage: {}'.format(problem))
    finally:
        progress.close()
    check.complain(error)
    return None


# -- Kamera-Schalter und Profile ----------------------------------------------

def show_switches():
    settings = _settings()
    if settings is None:
        return
    client = settings.client()

    def load():
        user = client.optional('/api/profile')
        if not switches.may_switch(user):
            return user, None, None, None
        config = client.config()
        try:
            activity = switches.read_activity(client)
        except (FrigateError, OSError, ValueError) as error:
            # Dann gilt der Stand aus der Konfiguration
            kodi.log('Zustand der Kameras: {}'.format(error))
            activity = None
        answer = client.optional('/api/profiles') if switches.profiles(config) else None
        return user, config, activity, switches.active_profile(answer)
    found = _ask(load)
    if found is None:
        return
    user, config, activity, profile = found
    if config is None:
        _complain(kodi.text(30760).format(user.get('username') or '?', user.get('role')))
        return
    _Switches(client, config, activity, profile).run()


class _Switches:
    def __init__(self, client, config, activity, profile):
        self._client = client
        self._cameras = switches.cameras(config)
        self._states = switches.states(config, activity)
        self._profiles = switches.profiles(config)
        self._profile = profile

    def run(self):
        chosen = -1     # erst nach einer Änderung etwas vormarkieren
        while True:
            entries, tasks = [], []
            if self._profiles:
                entries.append(xbmcgui.ListItem(
                    kodi.text(30761), self._profile_title(self._profile)))
                tasks.append(self._choose_profile)
            for camera, title in self._cameras.items():
                entries.append(xbmcgui.ListItem(title, self._summary(camera)))
                tasks.append(lambda camera=camera: self._one_camera(camera))
            if not entries:
                _complain(kodi.text(30424))
                return
            chosen = xbmcgui.Dialog().select(
                kodi.text(30656), entries, preselect=chosen, useDetails=True)
            if chosen < 0:
                return
            if tasks[chosen]() is False:
                return

    def _summary(self, camera):
        """Nennt nur, was ausgeschaltet ist."""
        states = self._states[camera]
        if states.get('enabled') is False:
            return kodi.text(30763)
        off = [kodi.text(FEATURE_TEXTS[topic]) for topic, active in states.items()
               if not active]
        return kodi.text(30765).format(', '.join(off)) if off else kodi.text(30764)

    def _one_camera(self, camera):
        chosen = -1
        states, title = self._states[camera], self._cameras[camera]
        while states:
            topics = list(states)
            entries = [_state_line(topic, states[topic]) for topic in topics]
            chosen = xbmcgui.Dialog().select(title, entries, preselect=chosen)
            if chosen < 0:
                return
            topic = topics[chosen]
            wanted = not states[topic]
            if not wanted and not self._sure(title, topic):
                continue
            if self._order(lambda: switches.switch(
                    self._client, camera, topic, wanted)):
                states[topic] = wanted
                # Frigate schaltet die Bewegungserkennung bei Bedarf selbst mit
                kodi.notify(title, _state_line(topic, wanted), seconds=3)

    @staticmethod
    def _sure(title, topic):
        text = kodi.text(30748).format(kodi.text(FEATURE_TEXTS[topic]), title)
        if topic in WARNINGS:
            text += '\n' + kodi.text(WARNINGS[topic])
        return xbmcgui.Dialog().yesno(_name(), text)

    def _order(self, work):
        """Rückgabe: ob Frigate die Änderung bestätigt hat."""
        done = _ask(work)
        if done is False:
            _complain(kodi.text(30766))
        return bool(done)

    def _profile_title(self, name):
        if name is None:
            return ''
        return self._profiles.get(name) or kodi.text(30762)

    def _choose_profile(self):
        names = [switches.NO_PROFILE] + list(self._profiles)
        choice = xbmcgui.Dialog().select(
            kodi.text(30761), [self._profile_title(name) for name in names],
            preselect=names.index(self._profile) if self._profile in names else -1)
        if choice < 0 or names[choice] == self._profile:
            return None
        name = names[choice]
        if not xbmcgui.Dialog().yesno(_name(), kodi.text(30767).format(
                self._profile_title(name))):
            return None
        if self._order(lambda: switches.choose_profile(self._client, name)):
            kodi.notify(kodi.text(30761), self._profile_title(name), seconds=3)
            # Ein Profil ändert viele Schalter auf einmal, deshalb neu abfragen
            show_switches()
            return False
        return None


def _state_line(topic, active):
    # Farbig ist nur der Punkt, farbige Schrift wäre auf der Markierung unlesbar
    return '{}  {}: {}'.format(
        _colored(COLOR_GOOD if active else COLOR_BAD, '●'),
        kodi.text(FEATURE_TEXTS[topic]), kodi.text(30405 if active else 30406))


# -- Systemstatus --------------------------------------------------------------

def show_status():
    settings = _settings()
    if settings is None:
        return
    client = settings.client(timeout=8)

    def load():
        names = camera_names(client.config())
        return names, status.read(client.stats(), names)
    found = _ask(load)
    if found is not None:
        xbmcgui.Dialog().textviewer(kodi.text(30657), '\n'.join(_status_lines(*found)))


def _status_lines(names, state):
    lines = [kodi.text(30770).format(state.version or '?')]
    if status.newer(state.version, state.latest):
        lines[0] += '  ·  ' + kodi.text(30771).format(state.latest)
    if state.uptime is not None:
        lines.append(kodi.text(30772).format(_uptime(state.uptime)))
    if state.cpu is not None and state.memory is not None:
        lines.append(kodi.text(30773).format(round(state.cpu), round(state.memory)))
    for name, speed in state.detectors:
        if speed is not None:
            lines.append(kodi.text(30774).format(name, _decimal(speed)))
    if state.storage:
        percent = 100.0 * state.storage.used / state.storage.total
        text = kodi.text(30775).format(
            _size(state.storage.used), _size(state.storage.total), round(percent))
        lines += ['', _colored(COLOR_BAD, text) if percent >= ALMOST_FULL else text]
    lines += ['', '[B]{}[/B]'.format(kodi.text(30776))]
    for camera in state.cameras:
        if camera.fps:
            text = kodi.text(30777).format(_decimal(camera.fps))
            if not camera.detecting:
                text += '  ·  ' + kodi.text(30779)
            mark = _colored(COLOR_GOOD, '●')
        else:
            text, mark = _colored(COLOR_BAD, kodi.text(30778)), _colored(COLOR_BAD, '●')
        lines.append('{}  {}:  {}'.format(mark, names[camera.name], text))
    return lines


def _colored(color, text):
    return '[COLOR {}]{}[/COLOR]'.format(color, text)


def _decimal(value):
    text = '{:.1f}'.format(value)
    return text.replace('.', ',') if xbmc.getLanguage(xbmc.ISO_639_1) == 'de' else text


def _size(megabytes):
    if megabytes >= 1024 * 1024:
        return _decimal(megabytes / 1024.0 / 1024.0) + ' TB'
    return '{} GB'.format(round(megabytes / 1024.0))


def _uptime(seconds):
    hours = int(seconds // 3600)
    if hours >= 48:
        return kodi.text(30780).format(hours // 24)
    if hours >= 1:
        return kodi.text(30781).format(hours)
    return dates.length(seconds)


# -- Aus dem Kontextmenü unter „Video-Add-ons“ ---------------------------------

def secure(camera, start, end, name=''):
    settings = _settings()
    if settings is not None:
        kodi.notify(name or camera, events.secure(
            settings.client(timeout=15), camera, float(start), float(end), name or camera))


def set_seen(identifier, seen):
    settings = _settings()
    if settings is None:
        return
    client = settings.client()
    try:
        if seen:
            client.mark_seen([identifier])
        else:
            client.mark_new(identifier)
    except FrigateError as error:
        kodi.log('Als gesehen markieren: {}'.format(error))
        kodi.notify(_name(), kodi.error_text(error), True)
        return
    xbmc.executebuiltin('Container.Refresh')
