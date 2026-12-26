#!/usr/bin/env python3
"""Baut aus dem Ordner addons/ das Kodi-Repository im Ordner zips/.

Aufruf:  python3 tools/build_repo.py

Für jedes Addon entsteht zips/<id>/<id>-<version>.zip samt Prüfsumme, dazu der
Index addons.xml. Bereits veröffentlichte Versionen werden nie überschrieben:
Wurde ein Addon geändert, ohne die Versionsnummer in addon.xml zu erhöhen,
bricht das Skript ab, denn Kodi würde das Update sonst nicht bemerken.
"""
import hashlib
import re
import shutil
import sys
import xml.etree.ElementTree as ElementTree
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'addons'
TARGET = ROOT / 'zips'

IGNORED_NAMES = {'__pycache__', '.git', '.github', '.gitignore', '.DS_Store',
                 'Thumbs.db', '.idea', '.vscode', 'tests'}
IGNORED_SUFFIXES = {'.pyc', '.pyo', '.zip', '.bak', '.swp'}
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]*$')
VERSION_PATTERN = re.compile(r'^\d+(\.\d+){1,3}([+~][A-Za-z0-9.~+]+)?$')


class BuildError(Exception):
    pass


def addon_files(folder):
    files = []
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder)
        if any(part in IGNORED_NAMES for part in relative.parts):
            continue
        if path.is_file() and path.suffix not in IGNORED_SUFFIXES:
            files.append((relative.as_posix(), path))
    return files


def read_addon(folder):
    try:
        root = ElementTree.parse(folder / 'addon.xml').getroot()
    except ElementTree.ParseError as error:
        raise BuildError('{}/addon.xml ist fehlerhaft: {}'.format(folder.name, error))
    addon_id, version = root.get('id', ''), root.get('version', '')
    if not ID_PATTERN.match(addon_id):
        raise BuildError('{}: ungültige Addon-ID "{}"'.format(folder.name, addon_id))
    if addon_id != folder.name:
        raise BuildError('Ordner "{}" muss wie die Addon-ID heißen: "{}"'.format(
            folder.name, addon_id))
    if not VERSION_PATTERN.match(version):
        raise BuildError('{}: ungültige Version "{}"'.format(addon_id, version))
    assets = [element.text.strip()
              for element in root.iterfind("extension[@point='xbmc.addon.metadata']/assets/*")
              if element.text]
    for asset in assets:
        if not (folder / asset).is_file():
            raise BuildError('{}: Datei "{}" aus addon.xml fehlt'.format(addon_id, asset))
    return addon_id, version, root, assets


def fingerprint_of_zip(path):
    with zipfile.ZipFile(path) as archive:
        return {info.filename: info.CRC for info in archive.infolist()
                if not info.is_dir()}


def build_zip(addon_id, version, files):
    """Rückgabe: (Pfad, ob die Datei neu ist)."""
    path = TARGET / addon_id / '{}-{}.zip'.format(addon_id, version)
    contents = {'{}/{}'.format(addon_id, name): source.read_bytes()
                for name, source in files}
    if path.exists():
        if fingerprint_of_zip(path) == {
                name: zlib.crc32(data) for name, data in contents.items()}:
            return path, False
        raise BuildError(
            '{0} wurde geändert, aber Version {1} ist schon veröffentlicht.\n'
            '  Bitte in addons/{0}/addon.xml die Versionsnummer erhöhen.'.format(
                addon_id, version))
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return path, True


def write_checksum(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_name(path.name + '.sha256').write_text(digest + '\n', encoding='ascii')


def write_index_page(repository_zip):
    """Seite, über die Kodi die Repository-ZIP per Webadresse findet."""
    for old in ROOT.glob('repository.*.zip'):
        old.unlink()
    copy = ROOT / repository_zip.name
    shutil.copyfile(repository_zip, copy)
    (ROOT / 'index.html').write_text(
        '<!DOCTYPE html>\n<html lang="de">\n<head><meta charset="utf-8">'
        '<title>Kodi-Repository</title></head>\n<body>\n<h1>Kodi-Repository</h1>\n'
        '<a href="{0}">{0}</a>\n<hr>\n</body>\n</html>\n'.format(copy.name),
        encoding='utf-8')


def main():
    folders = sorted(path.parent for path in SOURCE.glob('*/addon.xml'))
    if not folders:
        raise BuildError('Im Ordner addons/ liegt kein Addon.')

    addons, repository_zip = [], None
    for folder in folders:
        addon_id, version, root, assets = read_addon(folder)
        path, is_new = build_zip(addon_id, version, addon_files(folder))
        write_checksum(path)
        # Kodi lädt Symbol und Hintergrundbild direkt aus dem Ordner
        for asset in assets:
            destination = path.parent / asset
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / asset, destination)
        addons.append(root)
        if root.find("extension[@point='xbmc.addon.repository']") is not None:
            repository_zip = path
        print('{} {} {}'.format('neu       ' if is_new else 'unverändert', addon_id, version))

    index = ElementTree.Element('addons')
    index.extend(addons)
    ElementTree.indent(index, space='    ')
    index_path = TARGET / 'addons.xml'
    index_path.write_bytes(
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        + ElementTree.tostring(index, encoding='utf-8') + b'\n')
    write_checksum(index_path)
    if repository_zip:
        write_index_page(repository_zip)
    print('Index mit {} Addons geschrieben.'.format(len(addons)))


if __name__ == '__main__':
    try:
        main()
    except BuildError as problem:
        sys.exit('FEHLER: {}'.format(problem))
