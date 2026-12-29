"""Solcast Hobbyist client. Only the standard library is needed, including on Kodi.

A short, durable transaction reserves each metered request before opening the socket.
The foreground script and service can therefore share one local request budget.
No DB lock is held during HTTPS. Cached values are period-average AC power in kW,
indexed by the UTC end of their 30-minute interval.
"""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta
import hashlib
import http.client
import json
import math
import os
import re
import socket
import sqlite3
import ssl
import time

from .solar_sites import parse_site_details

FORECAST = 'forecasts'
HISTORY = 'estimated_actuals'
DAY = 86400
STEP = 1800
_BAD = 'Solcast hat keine gültigen Halbstundenwerte geliefert.'
_LIMIT = 'Solcast meldet ein Anfragelimit. Pause bis 00:00 UTC.'
_LIMITS = {429: _LIMIT, 402: 'Tariflimit erreicht. Pause bis 00:00 UTC. Tarif im Toolkit prüfen.'}
_STORAGE = 'Solcast-Speicher nicht verfügbar. Zum Schutz des Tageslimits pausiert der Abruf.'
_CAP = 'Das Tagesbudget reicht nicht für eine weitere Aktualisierung.'
_MAX_BYTES = 1024 * 1024
_CORRECT_FIRST = (400, 401, 403, 404, 422)


class _Failure(Exception):
    """Fixed, safe UI messages only. Do not return or log upstream responses."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def _attempt(previous, now, failure=None):
    """Keep the last outcome and the most recent success, never raw exceptions."""
    if failure is None:
        return dict(at=now, success=now, error='', status=200)
    return dict(at=now, success=previous.get('success', 0), error=str(failure),
                status=failure.status if isinstance(failure.status, int) else 0)


def _http_error(status, listing):
    if status == 401:
        return 'API-Schlüssel abgelehnt. Im Solcast Toolkit prüfen.'
    if status == 403:
        return 'Zugriff verweigert. Berechtigung und Solcast-Tarif prüfen.'
    if status in _LIMITS:
        return _LIMITS[status]
    if status in (400, 404, 422):
        if listing:
            return 'Anlagenliste nicht verfügbar. PV-Anlagen im Toolkit prüfen.'
        if status == 404:
            return 'Anlage nicht gefunden. Liste neu einlesen oder manuelle ID prüfen.'
        return 'Anfrage abgelehnt. Anlagen-ID und Solcast-Einstellungen prüfen.'
    if 300 <= status < 400:
        return 'Unerwartete Weiterleitung. WLAN-Anmeldung und Netzwerk prüfen.'
    if 500 <= status < 600:
        return 'Serverfehler bei Solcast. Später erneut versuchen.'
    return 'Unerwartete Antwort von Solcast. Verbindungsdiagnose öffnen.'


def _parse(raw, kind):
    """Reject malformed data atomically, retaining any previously good cache."""
    try:
        rows = json.loads(raw)[kind]
        if not isinstance(rows, list) or not rows or len(rows) > 1024:
            raise ValueError()
        points = {}
        for row in rows:
            if row.get('period', 'PT30M') != 'PT30M':
                raise ValueError()
            # Solcast routinely uses seven fractional digits. Python 3.8's
            # fromisoformat accepts only three or six, so remove trailing zeros.
            stamp = re.fullmatch(
                r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.0{1,9})?(Z|[+-]\d\d:\d\d)',
                row['period_end'])
            if not stamp or isinstance(row['pv_estimate'], bool):
                raise ValueError()
            offset = stamp[2] if stamp[2] != 'Z' else '+00:00'
            end = int(datetime.fromisoformat(stamp[1] + offset).timestamp())
            kw = float(row['pv_estimate'])
            if end % STEP or not math.isfinite(kw) or kw < 0:
                raise ValueError()
            points[end] = kw
        return points
    except (KeyError, ValueError, TypeError, IndexError, AttributeError,
            OverflowError, OSError, RecursionError):
        raise _Failure(_BAD) from None


def _request(key, path):
    # Fixed host, no redirects and no key in URL. Never return error bodies.
    headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json',
               'User-Agent': 'Kodi-Solcast/1.3'}
    try:
        ctx = ssl.create_default_context()
        with closing(http.client.HTTPSConnection('api.solcast.com.au', timeout=3.5,
                                                 context=ctx)) as conn:
            conn.request('GET', path, headers=headers)
            response = conn.getresponse()
            status = response.status
            if status != 200:
                raise _Failure(_http_error(status, path.startswith('/rooftop_sites?')), status)
            raw = response.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise _Failure('Die Antwort von Solcast ist zu groß.')
            return raw
    except ssl.SSLCertVerificationError:
        raise _Failure('TLS-Zertifikat ungültig. Gerätezeit und Zertifikate prüfen.') from None
    except ssl.SSLError:
        raise _Failure('TLS-Verbindung fehlgeschlagen. System und Netzwerk prüfen.') from None
    except socket.gaierror:
        raise _Failure('DNS-Auflösung fehlgeschlagen. DNS und Internetzugang prüfen.') from None
    except (socket.timeout, TimeoutError):
        raise _Failure('Zeitüberschreitung. Internetzugang prüfen und erneut versuchen.') from None
    except ConnectionRefusedError:
        raise _Failure('Verbindung abgelehnt. Firewall und Netzwerk prüfen.') from None
    except (ConnectionError, http.client.HTTPException):
        raise _Failure('Verbindung unterbrochen. Netzwerk prüfen und erneut versuchen.') from None
    except (OSError, ValueError):
        raise _Failure('Solcast nicht erreichbar. Internetverbindung prüfen.') from None


def _fetch(key, site, kind):
    hours = 168 if kind == FORECAST else 24
    path = '/rooftop_sites/{}/{}?format=json&hours={}'.format(site, kind, hours)
    return _parse(_request(key, path), kind)


@contextmanager
def _transaction(db):
    """One transactional document per Kodi profile, shared by all interpreters."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
        row = db.execute('SELECT body FROM state WHERE id=1').fetchone()
        data = json.loads(row[0]) if row else {'usage': {}}
        yield data
        content = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        if not row or content != row[0]:
            db.execute('INSERT OR REPLACE INTO state(id,body) VALUES(1,?)', (content,))


def _midnight(now):
    return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)


def _slots(day, rounds):
    """Plan in local wall time, so scheduling follows daylight saving changes."""
    return [int((day + timedelta(minutes=360 + round(i * 720 / max(1, rounds - 1)))).timestamp())
            for i in range(rounds)]


def _plan(data, cache, now, rounds, available, history):
    """Return due endpoints and next wake time. Catch up only the newest slot."""
    if not rounds or data.get('invalid'):
        return [], 0
    day = _midnight(now)
    start = int(day.timestamp())
    slots = _slots(day, rounds)
    tomorrow = _slots(day + timedelta(days=1), rounds)[0]
    reset = (now // DAY + 1) * DAY
    cold = not cache or not all(item.get('updated') and
                                any(int(t) > now for t in item['points']) for item in cache)
    if available < 1 or data.get('blocked', 0) > now:
        wake = reset if cold else min([s for s in slots if s >= reset] + [tomorrow])
        return [], max(reset, wake, data.get('blocked', 0) + 60)
    if data.get('blocked', 0) + 60 > now:
        # Give Solcast a minute to roll over its own counters after a limit.
        return [], data['blocked'] + 60
    if data.get('pause', 0) > now:
        return [], data['pause']
    future = [s for s in slots if s > now]
    due = max([s for s in slots if s <= now] or [0])
    last = data.get('last', 0)
    # A cold start before 06:00 replaces that day's first scheduled pull.
    ready = due > last and not (due == slots[0] and start <= last < slots[0])
    tasks = []
    want_history = history and rounds >= 2 and data.get('history', 0) < start
    if cold or ready:
        if want_history and due == slots[-1] and last >= start and not cold:
            tasks.append(HISTORY)
        else:
            tasks.append(FORECAST)
            # For the first partial day, recover a missing morning immediately.
            if want_history and available >= 2 and now >= start + STEP:
                ends = range((start // STEP + 1) * STEP, now + 1, STEP)
                if cold or any(str(t) not in item['points'] for item in cache for t in ends):
                    tasks.append(HISTORY)
    if start <= last < slots[0] and future:
        future = [s for s in future if s != slots[0]]
    return tasks, (future or [tomorrow])[0]


def _merge(item, kind, points, now):
    # Do not mark a stale response or wrong endpoint as a fresh update. Allow
    # one half-hour of skew at the edge between estimates and forecasts.
    if not points or (kind == FORECAST and (
            min(points) < now - STEP or min(points) > now + 2 * STEP
            or max(points) <= now or max(points) > now + 14 * DAY + STEP)):
        raise _Failure(_BAD)
    if kind == HISTORY and (max(points) > now + STEP or
                            max(points) < now - 4 * STEP or min(points) < now - 7 * DAY - STEP):
        raise _Failure(_BAD)
    old = item['points']
    # Preserve elapsed intervals after the forecast window has moved forward.
    # History estimates supersede any forecasts at the same timestamp.
    for end, kw in points.items():
        key = str(end)
        if kind == HISTORY or key not in old or not old[key][1]:
            old[key] = [kw, kind == HISTORY]
    item['points'] = {t: v for t, v in old.items()
                      if now - 2 * DAY < int(t) <= now + 15 * DAY}
    if kind == FORECAST:
        item['updated'] = now


def _key_error(key):
    if not key:
        return 'Bitte den Solcast-API-Schlüssel eintragen.'
    if not re.fullmatch(r'[A-Za-z0-9._~+\-=/]{1,256}', key):
        return 'Ungültiges Format des Solcast-API-Schlüssels.'
    return ''


def _settings(key, sites):
    problem = _key_error(key)
    if problem:
        return problem
    if len(sites) == 2 and not sites[0] and sites[1]:
        return 'Bitte die erste Anlagen-ID ausfüllen oder beide Felder leeren.'
    if len(sites) not in (1, 2) or not all(
            re.fullmatch(r'[A-Za-z0-9_\-]{1,128}', s) for s in sites):
        return 'Bitte eine oder zwei gültige Solcast-Anlagen-IDs eintragen.'
    if len(set(s.lower() for s in sites)) < len(sites):
        return 'Die beiden Anlagen-IDs müssen unterschiedlich sein.'
    return ''


def _snapshot(data, config, count, limit, automatic, history, now, invalid=''):
    used = data['usage'].get(str(now // DAY), 0)
    same = config == data.get('config')
    cache = data.get('cache', []) if same else []
    error = invalid or (data.get('error', '') if same else '')
    busy = data.get('expires', 0) > now
    if data.get('blocked', 0) > now:
        error = _LIMITS.get(data.get('blocked_status'), _LIMIT)
    elif error in _LIMITS.values():
        error = ''
    elif limit and limit < count and not invalid:
        error = 'Das Tagesbudget ist kleiner als die Anzahl der Anlagen.'
    tasks, wake = [], 0
    if automatic and not invalid and not busy and count:
        planned, wake = _plan(data if same else {'blocked': data.get('blocked', 0)},
                              cache, now, limit // count, (limit - used) // count, history)
        tasks = [(kind, 0) for kind in planned]
        # If Kodi stopped mid-round, resume at the next missing site. Do not
        # replay already billed requests or continue across a quota reset.
        pending = data.get('pending') if same else None
        if (pending and not error and pending['at'] // DAY == now // DAY
                and 0 <= now - pending['at'] < STEP):
            free = limit - used
            resume = []
            for kind, first in pending['tasks']:
                if (kind not in (FORECAST, HISTORY) or not 0 <= first < count
                        or (kind == HISTORY and not history) or free < count - first):
                    break
                resume.append((kind, first))
                free -= count - first
            if resume:
                tasks = resume
    series = [sorted((int(t), values[0]) for t, values in site['points'].items()
                     if int(t) > now - 2 * DAY) for site in cache]
    updated = min((item.get('updated', 0) for item in cache), default=0)
    info = dict(series=series or [[] for _ in range(count)], used=used, limit=limit,
                updated=updated, error=error, busy=busy, next=now if tasks else wake,
                checks=[item.get('checks', {}) for item in cache],
                invalid=bool(same and data.get('invalid')))
    return info, tasks


def _run(db, config, key, sites, limit, automatic, history, mode, clock, stopping):
    invalid = _settings(key, sites)
    count = len(sites)
    token = os.urandom(16).hex()
    now = clock()
    day = str(now // DAY)
    with _transaction(db) as data:
        info, tasks = _snapshot(data, config, count, limit, automatic, history, now, invalid)
        if invalid or mode == 'read' or info['busy'] or data.get('blocked', 0) > now:
            return info
        if mode == 'manual':
            if info['used'] + count > limit:
                info['error'] = _CAP if limit else 'Das Tagesbudget ist auf 0 gesetzt.'
                return info
            tasks = [(FORECAST, 0)]
        if not tasks:
            return info
        if config != data.get('config'):
            # Changing credentials or sites must never replenish the daily quota.
            data.update(config=config, last=0, history=0, pause=0, error='',
                        invalid=False, failures=0,
                        cache=[{'points': {}} for _ in sites])
        data['usage'] = {k: v for k, v in data['usage'].items() if int(k) >= int(day) - 30}
        data.pop('pending', None)
        data.update(owner=token, expires=now + 120)
    try:
        for pos, (kind, first) in enumerate(tasks):
            for index in range(first, count):
                if stopping is not None and stopping():
                    if mode == 'auto':
                        with _transaction(db) as data:
                            if data.get('owner') == token:
                                rest = [(kind, index)] + tasks[pos + 1:]
                                data['pending'] = dict(at=now, tasks=rest)
                    break
                with _transaction(db) as data:
                    now = clock()
                    if data.get('owner') != token or day != str(now // DAY):
                        break
                    if data['usage'].get(day, 0) >= limit or data.get('blocked', 0) > now:
                        break
                    # Commit BEFORE the HTTPS request. Even a crash or network
                    # failure must not make a spent request available again.
                    data['usage'][day] = data['usage'].get(day, 0) + 1
                    data.update(expires=now + 120, last=now)
                    if kind == HISTORY:
                        data['history'] = now
                points = _fetch(key, sites[index], kind)
                with _transaction(db) as data:
                    if data.get('owner') != token:
                        break
                    item = data['cache'][index]
                    _merge(item, kind, points, now)
                    item.setdefault('checks', {})[kind] = _attempt({}, now)
                    data.update(error='', pause=0, invalid=False, failures=0)
            else:
                continue
            break
    except _Failure as exc:
        with _transaction(db) as data:
            if data.get('owner') == token:
                item = data['cache'][index]
                checks = item.setdefault('checks', {})
                previous = item.get('updated', 0) if kind == FORECAST else 0
                checks[kind] = _attempt(checks.get(kind, {'success': previous}), now, exc)
                data['error'] = str(exc)
                if exc.status in _LIMITS:
                    data.update(blocked=(now // DAY + 1) * DAY, blocked_status=exc.status)
                elif exc.status in _CORRECT_FIRST:
                    # Do not spend one attempt every day with bad credentials.
                    # Corrected settings or an explicit manual retry unblock it.
                    data['invalid'] = True
                else:
                    failures = min(data.get('failures', 0) + 1, 4)
                    data.update(failures=failures, pause=now + STEP * 2 ** (failures - 1))
    finally:
        with _transaction(db) as data:
            if data.get('owner') == token:
                data.update(expires=0, owner='')
            info, _ = _snapshot(data, config, count, limit, automatic, history,
                                clock(), invalid)
    return info


def _discover(db, key, limit, automatic, mode, clock, stopping):
    """Cache the selected display fields for this key separately from forecast usage.

    Reuse the profile's network lease so a simultaneous dashboard and service
    startup can never both request the list. A failed rescan keeps the last list.
    """
    now = clock()
    tag = hashlib.sha256(key.encode('utf-8')).hexdigest()
    owner = os.urandom(16).hex()
    with _transaction(db) as data:
        entry = data.get('directory', {})
        if entry.get('account') != tag:
            entry = {'account': tag}
        rows = entry.get('rows', [])
        used = data['usage'].get(str(now // DAY), 0)
        busy = data.get('expires', 0) > now
        error = _key_error(key)
        result = dict(rows=rows, used=used, busy=busy, error=error, next=0, scanned=False,
                      scan=entry.get('scan', {}), details=entry.get('details', []))
        if error or busy or not limit or (stopping and stopping()):
            return result
        if data.get('blocked', 0) > now:
            result.update(error=_LIMITS.get(data.get('blocked_status'), _LIMIT),
                          next=data['blocked'] + 60 if automatic else 0)
            return result
        if rows and mode != 'scan':
            return result
        if mode in ('read', 'auto'):
            wait = entry.get('retry', 0)
            if entry.get('error') and entry['error'] not in _LIMITS.values():
                result['error'] = entry['error']
            if not automatic or entry.get('invalid'):
                return result
            if wait > now or mode == 'read':
                result['next'] = max(wait, now)
                return result
        data.update(owner=owner, expires=now + 60)
    # This metadata call is separate from the metered power data endpoints.
    try:
        raw = _request(key, '/rooftop_sites?format=json')
        try:
            sites = parse_site_details(raw)
        except ValueError as exc:
            # Empty or ambiguous lists require an explicit scan or manual IDs.
            raise _Failure(str(exc), 'invalid_list') from None
        rows = [(s['id'], s['label']) for s in sites]
        details = [dict(name=s['name'], azimuth=s['azimuth'], direction=s['direction'])
                   for s in sites]
        entry = dict(account=tag, rows=rows, details=details, scan=_attempt({}, now))
        result.update(rows=rows, details=details, scanned=True, error='')
    except _Failure as exc:
        error = str(exc)
        entry['scan'] = _attempt(result['scan'], now, exc)
        retry = ((now // DAY + 1) * DAY + 60 if exc.status in _LIMITS else now + STEP)
        invalid = exc.status in _CORRECT_FIRST or exc.status == 'invalid_list'
        if not rows:
            entry.update(error=error, retry=retry, invalid=invalid)
        result.update(error=error, next=retry if automatic and not invalid else 0)
    finally:
        with _transaction(db) as data:
            if data.get('owner') != owner:
                result.update(rows=[], busy=True, scanned=False)
            else:
                data.update(directory=entry, expires=0, owner='')
                result['scan'] = entry.get('scan', {})
                status = result['scan'].get('status')
                if status in _LIMITS:
                    data.update(blocked=(now // DAY + 1) * DAY, blocked_status=status)
    return result


def refresh(profile, key, sites, limit=10, automatic=True, history=True,
            mode='auto', now=None, stopping=None):
    """Get cached data and optionally refresh. Times are Unix seconds.

    mode='read' never contacts Solcast. 'auto' respects the daylight schedule
    and 'manual' explicitly requests one forecast round, never bypassing quota.
    sites=None selects account discovery. 'scan' refreshes the site list only.
    Series are sorted (UTC period_end, kW) pairs in input site order.
    """
    if mode not in ('auto', 'manual', 'read', 'scan'):
        raise ValueError('Unbekannter Aktualisierungsmodus')
    try:
        limit = max(0, min(10, int(limit)))
    except (TypeError, ValueError, OverflowError):
        limit = 0
    clock = (lambda: int(time.time())) if now is None else (lambda: int(now))
    key = str(key or '').strip()
    manual = sites is not None
    sites = [str(site or '').strip() for site in (sites or [])]
    try:
        os.makedirs(profile, mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(os.path.join(profile, 'solcast.sqlite3'), timeout=2)) as db:
            directory = None
            if not manual:
                directory = _discover(db, key, limit, automatic, mode, clock, stopping)
                sites = [entry[0] for entry in directory['rows']]
                if not sites:
                    # Keep one empty chart lane while the list is unavailable.
                    return dict(series=[[]], used=directory['used'], limit=limit,
                                updated=0, busy=directory['busy'], error=directory['error'],
                                next=directory['next'], detected=[], scan=directory['scan'])
            elif mode in ('read', 'scan') and not _settings(key, sites):
                # The settings check may verify manually selected IDs too. Never
                # change their order or start discovery during a manual forecast.
                directory = _discover(db, key, limit, automatic, mode, clock, stopping)
            # Preserve the v1.1 cache and schedule if the same IDs were entered by hand.
            config = hashlib.sha256(json.dumps([key, sites]).encode('utf-8')).hexdigest()
            scanning = mode == 'scan'
            if scanning or (directory and not manual and directory['error']):
                mode = 'read'
            info = _run(db, config, key, sites, limit, automatic, history, mode, clock, stopping)
            if directory:
                if manual:
                    by_id = {row[0].lower(): detail for row, detail in
                             zip(directory['rows'], directory['details'])}
                    if by_id:
                        info['site_details'] = [by_id.get(site.lower(), {}) for site in sites]
                else:
                    info['detected'] = [entry[1] for entry in directory['rows']]
                    info['site_details'] = directory['details']
                info['scan'] = directory['scan']
                if directory['error'] and (not manual or scanning):
                    info.update(error=directory['error'], next=directory['next'])
                info['scan_ok'] = directory['scanned']
            # Only show the last characters for comparison with the Toolkit.
            if not _settings(key, sites):
                info['suffixes'] = ['…' + s[-4:] if len(s) > 4 else '…' for s in sites]
            return info
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError, IndexError,
            AttributeError, OverflowError):
        return dict(series=[[] for _ in sites] if manual else [[]], used=limit, limit=limit, updated=0,
                    error=_STORAGE, next=0, busy=False)
