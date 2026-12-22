"""Strict inventories for the hash-locked release profiles; no dependency resolution."""
import hashlib
import json
import re
from pathlib import Path

FLATBUFFERS_SOURCE_EVIDENCE = {
    # Reviewed source archive: all shipped Python files match the locked wheel.
    '25.12.19': {
        'archive_sha256': 'f81c3162b1046fe8b84b9a0dbdd383e24fdbcf88583b9cb6028f90d04d90696a',
        'licence_sha256': '283ea6cc2997a1a70da0049e09adf9317bb60ca1b51279b65196b83a69e1996b',
    },
}


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def selected_requirements(root, modules):
    """Resolve lock inputs from catalog ownership without embedding module IDs."""
    selected = set(modules)
    requirements = {'requirements-core.txt'}
    if not selected:
        return frozenset(requirements)
    catalog_path = root / 'Application/modules/catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    known = {module['id']: module for module in catalog['modules']}
    unknown = selected - known.keys()
    if unknown:
        raise ValueError('Selected module is missing from the source catalog')
    for module_id in selected:
        requirements.update(known[module_id].get('requirements_files', ()))
    return frozenset(requirements)


def matching_profiles(requirements, manifest):
    selected = frozenset(path.replace('\\', '/') for path in requirements)
    return [profile for profile in manifest['profiles']
            if frozenset(path.replace('\\', '/') for path in
                         profile.get('requirements_files', ('requirements-core.txt',))) == selected]


def profile_matches(lock, requirements, manifest):
    """Check a lock against a requirement set declared by the profile manifest."""
    matches = matching_profiles(requirements, manifest)
    return len(matches) == 1 and lock.name == matches[0]['lock_file']


def production_npm_packages(root):
    packages = json.loads((root / 'ui/package-lock.json').read_text(encoding='utf-8'))['packages']
    for path, entry in packages.items():
        if path and not entry.get('dev') and entry.get('version'):
            yield path, entry.get('name') or path.rsplit('node_modules/', 1)[-1], entry['version'], entry.get('license')


def parse_lock(path):
    records = {}
    pending = ''
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        continued = line.endswith('\\')
        pending += ' ' + (line[:-1].strip() if continued else line)
        if continued:
            continue
        match = re.fullmatch(r'\s*([A-Za-z0-9][\w.-]*)==([A-Za-z0-9][A-Za-z0-9.!+_-]*)((?:\s+--hash=sha256:[a-f0-9]{64})+)\s*', pending)
        if not match:
            raise ValueError(f'Unsupported or unhashed release lock entry in {Path(path).name}: {pending.strip()}')
        name = normalize(match[1])
        if name in records:
            raise ValueError(f'Duplicate normalized release lock package: {name}')
        records[name] = {'version': match[2], 'hashes': set(re.findall(r'--hash=sha256:([a-f0-9]{64})', match[3]))}
        pending = ''
    if pending or not records:
        raise ValueError('Incomplete or empty release lock: ' + Path(path).name)
    return records


def supported_inventory(root):
    directory = root / 'requirements/constraints'
    manifest = json.loads((directory / 'profiles.json').read_text())
    if manifest.get('schema_version') != 1 or not isinstance(manifest.get('profiles'), list) or not manifest['profiles']:
        raise ValueError('Unsupported dependency profile manifest')
    inventory = {}
    seen = set()
    for profile in manifest['profiles']:
        name = profile['lock_file']
        if Path(name).name != name or name in seen:
            raise ValueError('Profile lock must be a filename')
        seen.add(name)
        for package, pin in parse_lock(directory / name).items():
            old = inventory.get(package)
            if old and old != pin:
                raise ValueError('Supported profiles disagree on version or artifact hashes: ' + package)
            inventory[package] = pin
    bootstrap = parse_lock(directory / 'bootstrap.txt')
    spec = manifest['bootstrap']
    if bootstrap != {'pip': {'version': spec['version'], 'hashes': {spec['sha256']}}}:
        raise ValueError('Bootstrap lock and profile manifest do not match')
    for name, pin in bootstrap.items():
        if name in inventory and inventory[name] != pin:
            raise ValueError('Bootstrap conflicts with supported profile: ' + name)
        inventory[name] = pin
    return inventory


def selected_inventory(root, lock):
    pins = parse_lock(lock)
    directory = root / 'requirements/constraints'
    manifest_path = directory / 'profiles.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if (lock.name not in {profile['lock_file'] for profile in manifest['profiles']}
                or parse_lock(directory / lock.name) != pins):
            raise ValueError('Selected lock differs from its supported profile')
    if (directory / 'bootstrap.txt').exists():
        for name, pin in parse_lock(directory / 'bootstrap.txt').items():
            if name in pins and pins[name] != pin:
                raise ValueError('Bootstrap conflicts with selected profile: ' + name)
            pins[name] = pin
    return pins


def verify_recorded_notice(site, row):
    import base64

    target = (site / row[0]).resolve()
    if len(row) < 3 or not row[1].startswith('sha256='):
        raise ValueError('Recorded package licence has no SHA-256 evidence: ' + row[0])
    if not target.is_relative_to(site.resolve()):
        raise ValueError('Recorded package licence is outside installed packages')
    raw = target.read_bytes()
    expected = 'sha256=' + base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
    if not target.is_relative_to(site.resolve()) or row[1] != expected or row[2] != str(len(raw)):
        raise ValueError('Recorded package licence differs from installed RECORD: ' + row[0])


def notice_coverage(root, records):
    if not (root / 'requirements/constraints/profiles.json').exists():
        return []
    errors = []
    for name, pin in supported_inventory(root).items():
        if ('python', name, pin['version']) not in records:
            errors.append(f'Notice needs updating for supported profiles: {name}=={pin["version"]}. Generate and review a candidate notice from a stage covering all supported profiles.')
    return errors


def verify_generation_inventory(root, components):
    """A notice may cover the union, but a smaller selected stage need not contain it."""
    if not (root / 'requirements/constraints/profiles.json').exists():
        return
    versions = {}
    for component in components:
        if component['ecosystem'] != 'python':
            continue
        name = normalize(component['name'])
        if name in versions:
            raise ValueError('Duplicate staged distribution: ' + name)
        versions[name] = component['version']
    missing = [f'{name}=={pin["version"]}' for name, pin in supported_inventory(root).items()
               if versions.get(name) != pin['version']]
    if missing:
        raise ValueError('Notice evidence stage does not cover supported profiles: ' + ', '.join(missing))


def wheel_notice_evidence(root, stage, info, metadata, download):
    """Read licence files from a pinned wheel, binding them to the installed RECORD."""
    import base64
    import csv
    import io
    import zipfile

    name, version = metadata['Name'], metadata['Version']
    pin = supported_inventory(root).get(normalize(name))
    if not pin or pin['version'] != version:
        raise ValueError('No supported wheel pin for licence evidence: ' + name)
    release = json.loads(download(f'https://pypi.org/pypi/{name}/{version}/json'))
    candidates = [item for item in release['urls'] if item['packagetype'] == 'bdist_wheel'
                  and item['digests']['sha256'] in pin['hashes']]
    site = stage / 'python/Lib/site-packages'
    with (info / 'RECORD').open(encoding='utf-8', newline='') as stream:
        installed = {row[0]: row for row in csv.reader(stream) if row}
    for candidate in candidates:
        raw = download(candidate['url'])
        if hashlib.sha256(raw).hexdigest() not in pin['hashes']:
            raise ValueError('Licence wheel does not match locked artifact hash: ' + name)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            # Bind every wheel-owned payload to installed files, excluding installer-mutated metadata.
            payload = [p for p in archive.namelist() if not p.endswith('/') and '.dist-info/' not in p]
            if not payload or any('.data/' in p for p in payload):
                continue
            matched = True
            for rel in payload:
                row = installed.get(rel)
                target = (site / rel).resolve()
                value = archive.read(rel)
                expected = 'sha256=' + base64.urlsafe_b64encode(hashlib.sha256(value).digest()).decode().rstrip('=')
                if (not target.is_relative_to(site.resolve()) or not row or len(row) < 3
                        or row[1] != expected or row[2] != str(len(value))
                        or not target.is_file() or hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(value).digest()):
                    matched = False
                    break
            if not matched:
                continue
            evidence = []
            for rel in archive.namelist():
                if not rel.endswith('/') and re.match(r'(?i)^(licen[cs]e|copying|notice|copyright|third.?party)', Path(rel).name):
                    value = archive.read(rel)
                    if b'\0' in value:
                        raise ValueError('Non-text legal evidence in pinned wheel: ' + rel)
                    evidence.append((candidate['url'] + '#' + rel, value.decode('utf-8-sig').strip()))
            if evidence:
                return evidence
            if normalize(name) == 'flatbuffers' and re.fullmatch(r'\d+\.\d+\.\d+', version):
                # This wheel omits licence files. Bind the upstream licence to the
                # hash-locked wheel by comparing every shipped Python source file.
                import tarfile
                spec = FLATBUFFERS_SOURCE_EVIDENCE.get(version)
                if not spec:
                    raise ValueError('FlatBuffers source/licence evidence needs review for version ' + version)
                url = f'https://codeload.github.com/google/flatbuffers/tar.gz/refs/tags/v{version}'
                source_raw = download(url)
                if hashlib.sha256(source_raw).hexdigest() != spec['archive_sha256']:
                    raise ValueError('FlatBuffers source archive differs from reviewed SHA-256')
                with tarfile.open(fileobj=io.BytesIO(source_raw)) as source:
                    members = {member.name.split('/', 1)[-1]: member for member in source.getmembers() if member.isfile()}
                    for rel in payload:
                        member = members.get('python/' + rel)
                        if not member or source.extractfile(member).read() != archive.read(rel):
                            raise ValueError('FlatBuffers upstream sources differ from the locked wheel')
                    licence = members.get('LICENSE')
                    if not licence:
                        raise ValueError('FlatBuffers upstream licence is missing')
                    text = source.extractfile(licence).read().decode('utf-8-sig').strip()
                    if hashlib.sha256(text.encode()).hexdigest() != spec['licence_sha256']:
                        raise ValueError('FlatBuffers licence differs from reviewed SHA-256')
                    return [(url + '#LICENSE', text)]
    raise ValueError('No licence text in a locked wheel matching the staged package: ' + name)
