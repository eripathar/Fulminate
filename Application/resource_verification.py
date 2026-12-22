"""Verify source, staged and zipped resources used by the portable application."""
from __future__ import annotations

import argparse
import configparser
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import sqlite3
import sys
from zipfile import ZipFile

from openpyxl import load_workbook

# The packagers invoke this file directly with Python's isolated mode.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Application.business_workflows.upcoming_feed import FeedRejected, parse_upcoming

# Mirrors scripts/public-sync/sync_paths.py; public sync already excludes these from source.
PRIVATE_CAPTCHA_FILES = {
    'application/browser_core/captcha_worker.py',
    'application/browser_core/captcha_runtime.py',
    'application/browser_core/captcha_events.py',
    'application/utilities/search_tp/captcha_interaction.py',
    'application/modules/captcha_auto.py',
    'application/modules/captcha_events.py',
}
CONTROL_FILES = {'remote_access_policy.json', '.fulminate-storage.json', '.fulminate-workspace.lock', '.fulminate-owner.json'}

REQUIRED = (
    'Application/utilities/self_invoice/Self_invoice_format.xlsx',
    'Application/processing/reco/gstr1_ewb_einv/reference_data/tamil_nadu/TN_EWaybill_Exemption_HSN_Master.xlsx',
    'Application/modules/catalog.json',
    'Application/storage/schema.sql',
    'Application/security/alembic.ini',
    'Application/security/RecoverAdministrator.bat',
    'Application/credentials/migrations/env.py',
    'Application/credentials/migrations/script.py.mako',
    'upcoming.json',
)
MIGRATIONS = 'Application/credentials/migrations/versions'


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_source(root: Path) -> dict[str, str]:
    root = root.resolve()
    migrations = sorted((root / MIGRATIONS).glob('*.py'))
    if not migrations:
        raise ValueError('Credential migration scripts are missing')
    names = list(REQUIRED) + [path.relative_to(root).as_posix() for path in migrations]
    contents = {}
    for name in names:
        path = root / name
        if not path.is_file():
            raise ValueError(f'Required resource is missing: {name}')
        contents[name] = path.read_bytes()
    json.loads(contents['Application/modules/catalog.json'].decode('utf-8'))
    try:
        parse_upcoming(contents['upcoming.json'])
    except FeedRejected as exc:
        raise ValueError(f'Bundled calendar is invalid: {exc}') from None
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(contents['Application/security/alembic.ini'].decode('utf-8-sig'))
    if not config.get('alembic', 'script_location', fallback=''):
        raise ValueError('Alembic script location is missing')
    connection = sqlite3.connect(':memory:')
    try:
        connection.executescript(contents['Application/storage/schema.sql'].decode('utf-8-sig'))
    finally:
        connection.close()
    for name in REQUIRED[:2]:
        book = load_workbook(io.BytesIO(contents[name]), read_only=True, data_only=True)
        book.close()
    return {name: _sha(data) for name, data in contents.items()}


def verify_stage(stage: Path, expected: dict[str, str]) -> None:
    for name, sha in expected.items():
        path = stage / name
        if not path.is_file() or _sha(path.read_bytes()) != sha:
            raise ValueError(f'Staged resource is missing or changed: {name}')
    verify_source(stage)


def verify_zip(archive: Path, expected: dict[str, str]) -> None:
    with ZipFile(archive) as data:
        names = data.namelist()
        for name, sha in expected.items():
            matches = [entry for entry in names if entry == name or entry.endswith('/' + name)]
            if len(matches) != 1 or _sha(data.read(matches[0])) != sha:
                raise ValueError(f'ZIP resource is missing, duplicated or changed: {name}')


def verify_public_package(names, read, modules) -> None:
    expected = [{key: module[key] for key in ('id', 'version', 'min_registry_version')}
                for module in modules if module.get('public_selected')]
    if any(module['id'] == 'download-api' for module in modules):
        raise ValueError('Public catalog includes Direct API Downloads')
    if json.loads(read('module-manifest.json'))['modules'] != expected:
        raise ValueError('Packaged module selection differs from the public catalog')
    for name in names:
        path = PurePosixPath(name.lower())
        if path.parts[:2] == ('application', 'direct_api') or path.as_posix() == 'application/modules/download_api.py':
            raise ValueError('Public package contains Direct API implementation')
        if path.as_posix() in PRIVATE_CAPTCHA_FILES or (path.parts[0] == 'captcha' and path.suffix == '.onnx'):
            raise ValueError('Public package contains automatic CAPTCHA implementation')
        in_application = path.parts[0] == 'application'
        if (path.parts[0] in {'app_data', 'downloads', 'logs'} or
                path.name in {'app_settings.txt', 'app_settings.json', 'clients.xlsx', 'clients.zip', '.env'} or
                path.name in CONTROL_FILES or
                (in_application and ({'app_data', 'logs'} & set(path.parts) or path.suffix == '.log')) or
                path.name.startswith('.env.') or path.suffix in {'.db', '.sqlite', '.sqlite3'}):
            raise ValueError('Public package contains a settings, credential or client data file')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path.cwd())
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--zip', type=Path)
    args = parser.parse_args()
    expected = verify_source(args.source)
    catalog_name = 'Application/modules/catalog.json'
    modules = json.loads((args.source / catalog_name).read_bytes())['modules']
    public = any('public_selected' in module for module in modules)
    if args.stage:
        verify_stage(args.stage, expected)
        if public:
            names = (path.relative_to(args.stage).as_posix() for path in args.stage.rglob('*'))
            verify_public_package(names, lambda name: (args.stage / name).read_bytes(), modules)
    if args.zip:
        verify_zip(args.zip, expected)
        if public:
            with ZipFile(args.zip) as data:
                prefix = next(name.removesuffix(catalog_name) for name in data.namelist()
                              if name == catalog_name or name.endswith('/' + catalog_name))
                names = (name.removeprefix(prefix) for name in data.namelist() if name != prefix)
                verify_public_package(names, lambda name: data.read(prefix + name), modules)
    print(f'Verified {len(expected)} required application resources.')


if __name__ == '__main__':
    main()
