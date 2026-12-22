"""Native release evidence shared by the notice generator and release gate."""
import ast
import configparser
import base64
import csv
import hashlib
import io
import json
import re
import textwrap
import zipfile
from pathlib import Path
from email.parser import Parser


def digest(data):
    return hashlib.sha256(data).hexdigest()


def python_archive_evidence(root, archive):
    """Use the build's existing pin, never a hash supplied by the archive itself."""
    script = (root / 'build/pre-alpha/stage-verification.ps1').read_text(encoding='utf-8-sig')
    version = json.loads((root / 'requirements/constraints/profiles.json').read_text())['python_version']
    pin = re.search(r"'" + re.escape(version) + r"'\s*=\s*'([a-f0-9]{64})'", script)
    if not archive or not pin or digest(Path(archive).read_bytes()) != pin[1]:
        raise ValueError('Pinned Python archive is missing or its hash differs')
    with zipfile.ZipFile(archive) as z:
        return {'python/' + n[6:]: digest(z.read(n)) for n in z.namelist()
                if n.startswith('tools/') and not n.endswith('/')}


def _report_path(stage, value):
    if not isinstance(value, str) or '\\' in value or any(p in ('', '.', '..') for p in value.split('/')):
        raise ValueError('Unsafe Microsoft evidence path')
    target = stage / value
    if not target.resolve().is_relative_to(stage.resolve()) or not target.is_file():
        raise ValueError('Microsoft evidence file is missing or outside the stage')
    return target


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError('Malformed Microsoft evidence hash')
    return value


def _relative_path(item):
    value = item.get('path')
    if not isinstance(value, str):
        raise ValueError('Microsoft evidence path must be text')
    return value.replace('\\', '/')


def _wheel_owner(stage, item, binary):
    owners = item.get('owner')
    if not isinstance(owners, list) or len(owners) != 1:
        raise ValueError('Wheel runtime must have one distribution owner')
    normalize = lambda name: re.sub(r'[-_.]+', '-', name).lower()
    matches = []
    site = stage / 'python/Lib/site-packages'
    for info in site.glob('*.dist-info'):
        metadata = Parser().parsestr((info / 'METADATA').read_text(encoding='utf-8'))
        if (normalize(metadata['Name']) != normalize(owners[0]['name'])
                or metadata['Version'] != owners[0]['version']):
            continue
        with (info / 'RECORD').open(encoding='utf-8', newline='') as stream:
            for row in csv.reader(stream):
                if len(row) >= 3 and (site / row[0]).resolve() == binary.resolve():
                    expected = 'sha256=' + base64.urlsafe_b64encode(bytes.fromhex(item['sha256'])).decode().rstrip('=')
                    if row[1] == expected and row[2] == str(binary.stat().st_size):
                        matches.append(info)
    if len(matches) != 1:
        raise ValueError('Wheel runtime distribution RECORD does not match')


# Exact DLL hashes and corresponding Microsoft installer and cabinet evidence.
_HISTORICAL_MSVC = {
    'a4c2229bdc2a2a630acdc095b4d86008e5c3e3bc7773174354f3da4f5beb9cde': (
        'https://download.visualstudio.microsoft.com/download/pr/1754ea58-11a6-44ab-a262-696e194ce543/3642E3F95D50CC193E4B5A0B0FFBF7FE2C08801517758B4C8AEB7105A091208A/VC_redist.x64.exe',
        '3642e3f95d50cc193e4b5a0b0ffbf7fe2c08801517758b4c8aeb7105a091208a',
        '8fafd6d0754ee53125902df1b67ef2db86eb7af4c097522f2fb58443501fecdd',
    ),
    '7c26614e1d733892c2deac7e245ce115504b1d80592dd0a01b08e3e5a55f89ca': (
        'https://download.visualstudio.microsoft.com/download/pr/ebdab8e5-1d7b-4d9f-a11b-cbb1720c3b12/843068991DAAA1F73AD9F6239BCE4D0F6A07A51F18C37EA2A867E9BECA71295C/VC_redist.x64.exe',
        '843068991daaa1f73ad9f6239bce4d0f6a07a51f18c37ea2a867e9beca71295c',
        '6e8ee73933678c55973e83366e48e948b394c7a36743a36b7224c95de979b13f',
    ),
}


def microsoft_evidence(stage, path):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 3:
        raise ValueError('Microsoft evidence requires schema 3; regenerate the runtime report')
    if Path(data['stage']).resolve() != stage.resolve():
        raise ValueError('Microsoft evidence belongs to another stage')
    if data.get('delivery_mode') != 'Bundled' or data.get('status') != 'technical-checks-passed' or data.get('errors') != []:
        raise ValueError('Microsoft bundled runtime technical checks did not pass')
    if (not isinstance(data.get('source_directory'), str) or not Path(data['source_directory']).is_absolute()
            or data.get('source_selection') not in ('manual', 'automatic') or data.get('entitlement') != 'unresolved'):
        raise ValueError('Microsoft evidence generation inputs or entitlement are missing')
    for name in ('source_files', 'copies', 'wheels'):
        if not isinstance(data.get(name), list) or not all(isinstance(x, dict) for x in data[name]):
            raise ValueError('Malformed Microsoft evidence collection: ' + name)
    sources = {}
    filenames = set()
    for source in data['source_files']:
        name = source['filename']
        if (not re.fullmatch(r'(?:concrt|msvcp|vcruntime)140(?:_[a-z0-9_]+)?\.dll', name)
                or name in filenames or name != source['original_filename'].lower()
                or source.get('microsoft_signature_valid') is not True or source.get('architecture') != 'x64'
                or not re.fullmatch(r'\d+(?:\.\d+){3}', source['version'])):
            raise ValueError('Invalid or duplicate signed Microsoft source evidence')
        filenames.add(name)
        sha = _sha(source['sha256'])
        if sha in sources:
            raise ValueError('Duplicate Microsoft source hash')
        sources[sha] = source
    if not sources or len({source['version'] for source in sources.values()}) != 1:
        raise ValueError('Microsoft sources are missing or have mixed runtime versions')
    accepted = {}
    for item in data['copies']:
        source = sources.get(_sha(item['sha256']))
        rel = _relative_path(item)
        binary = _report_path(stage, rel)
        if (not source or item.get('integrity') != 'verified' or rel in accepted
                or rel not in (source['filename'], 'python/' + source['filename'])
                or digest(binary.read_bytes()) != item['sha256']):
            raise ValueError('Microsoft copied DLL evidence does not match staged bytes')
        accepted[rel] = item['sha256']
    for item in data['wheels']:
        _sha(item['sha256'])
        rel = _relative_path(item)
        binary = _report_path(stage, rel)
        historical = item.get('microsoft_source') or {}
        if not isinstance(historical, dict):
            raise ValueError('Malformed historical Microsoft provenance')
        provenance = item.get('microsoft_provenance')
        expected = _HISTORICAL_MSVC.get(item['sha256'])
        valid = ((provenance == 'matches-verified-redist' and item['sha256'] in sources)
                 or (provenance == 'matches-verified-microsoft-distribution'
                     and expected is not None
                     and historical.get('sha256') == item['sha256']
                     and expected == (historical.get('installer_url'), historical.get('installer_sha256'),
                                      historical.get('payload_sha256'))
                     and historical.get('member') == 'msvcp140.dll_amd64'))
        if (not valid or item.get('wheel_integrity') != 'verified' or item.get('architecture') != 'x64'
                or not rel.startswith('python/Lib/site-packages/') or rel in accepted
                or digest(binary.read_bytes()) != item['sha256'] or item.get('rights') != 'unresolved'):
            raise ValueError('Microsoft wheel DLL evidence does not match staged bytes or provenance')
        _wheel_owner(stage, item, binary)
        accepted[rel] = item['sha256']
    data['packaging_authorization'] = 'project-owner-permitted; entitlement remains unresolved'
    return accepted, data


def pip_launcher_template(wheel):
    """Read constants from a verified installer without importing its code."""
    with zipfile.ZipFile(wheel) as z:
        template = next(ast.literal_eval(n.value) for n in ast.parse(z.read('pip/_vendor/distlib/scripts.py')).body
                        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'SCRIPT_TEMPLATE' for t in n.targets))
        installer = ast.parse(z.read('pip/_internal/operations/install/wheel.py'))
        maker = next(n for n in installer.body if isinstance(n, ast.ClassDef) and n.name == 'PipScriptMaker')
        override = next((n.value for n in maker.body if isinstance(n, ast.Assign)
                         and any(isinstance(t, ast.Name) and t.id == 'script_template' for t in n.targets)), None)
        if override is not None:
            if (not isinstance(override, ast.Call) or not isinstance(override.func, ast.Attribute)
                    or not isinstance(override.func.value, ast.Name) or override.func.value.id != 'textwrap'
                    or override.func.attr != 'dedent' or len(override.args) != 1 or override.keywords):
                raise ValueError('Unrecognized pinned pip script template')
            template = textwrap.dedent(ast.literal_eval(override.args[0]))
        templates = {group: z.read('pip/_vendor/distlib/' + kind + '64.exe')
                     for group, kind in [('console_scripts', 't'), ('gui_scripts', 'w')]}
    return template, templates


def launcher_evidence(root, stage, wheel, python_archive=None):
    spec = json.loads((root / 'requirements/constraints/profiles.json').read_text())['bootstrap']
    if not wheel or digest(Path(wheel).read_bytes()) != spec['sha256']:
        raise ValueError('Pinned pip wheel is missing or its hash differs')
    template, templates = pip_launcher_template(wheel)
    candidates = [(template, templates, None)]
    if python_archive:
        python_archive_evidence(root, python_archive)
        with zipfile.ZipFile(python_archive) as archive:
            bundled = [n for n in archive.namelist() if n.startswith('tools/Lib/ensurepip/_bundled/pip-') and n.endswith('.whl')]
            if len(bundled) != 1:
                raise ValueError('Pinned Python archive must contain one ensurepip installer')
            raw = archive.read(bundled[0])
        template, templates = pip_launcher_template(io.BytesIO(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            metadata = next(n for n in z.namelist() if n.endswith('.dist-info/entry_points.txt'))
            entrypoints = configparser.ConfigParser(interpolation=None)
            entrypoints.read_string(z.read(metadata).decode())
            target = entrypoints['console_scripts']['pip']
        version = json.loads((root / 'requirements/constraints/profiles.json').read_text())['python_version']
        aliases = {'pip': target, 'pip' + version.split('.')[0]: target, 'pip' + '.'.join(version.split('.')[:2]): target}
        candidates.append((template, templates, aliases))
    expected = {}
    site = stage / 'python/Lib/site-packages'
    for template, templates, pip_aliases in candidates:
        for info in site.glob('*.dist-info'):
            path = info / 'entry_points.txt'
            if not path.exists():
                continue
            config = configparser.ConfigParser(interpolation=None)
            config.optionxform = str
            config.read(path, encoding='utf-8')
            for group, launcher in templates.items():
                entries = list(config.items(group)) if config.has_section(group) else []
                if pip_aliases is not None:
                    # ensurepip may leave versioned pip launchers after a pip upgrade.
                    if info.name != 'pip-' + spec['version'] + '.dist-info' or group != 'console_scripts':
                        continue
                    if config.get(group, 'pip', fallback=None) != pip_aliases['pip']:
                        continue
                    entries = list(pip_aliases.items())
                for name, target in entries:
                    match = re.fullmatch(r'([\w.]+):([\w.]+)(?:\s*\[[^]]*\])?', target.strip())
                    if not match or Path(name).name != name:
                        continue
                    module, function = match.groups()
                    body = (template % dict(module=module, import_name=function.split('.')[0], func=function)).encode('utf-8')
                    interpreter = str((stage / ('python/pythonw.exe' if group == 'gui_scripts' else 'python/python.exe')).resolve())
                    if ' ' in interpreter:
                        interpreter = '"' + interpreter + '"'
                    prefix = launcher + ('#!' + interpreter + '\n').encode('utf-8')
                    for directory in (site / 'bin', stage / 'python/Scripts'):
                        binary = directory / (name + '.exe')
                        if not binary.exists():
                            continue
                        raw = binary.read_bytes()
                        if not raw.startswith(prefix):
                            continue
                        # Timestamp is variable; rebuild all other archive bytes exactly.
                        try:
                            with zipfile.ZipFile(io.BytesIO(raw[len(prefix):])) as z:
                                if z.namelist() != ['__main__.py']:
                                    continue
                                stamp = z.getinfo('__main__.py').date_time
                            out = io.BytesIO()
                            with zipfile.ZipFile(out, 'w') as z:
                                z.writestr(zipfile.ZipInfo('__main__.py', date_time=stamp), body)
                            if raw == prefix + out.getvalue():
                                expected[binary.relative_to(stage).as_posix()] = digest(raw)
                        except (ValueError, zipfile.BadZipFile):
                            continue
    return expected
