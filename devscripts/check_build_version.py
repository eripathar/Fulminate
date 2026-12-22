"""Verify the version stamped into the public Windows packages."""
import argparse
import ast
import json
from pathlib import Path
import re
import tomllib


def python_version(version):
    """Translate the prerelease spelling without introducing another version."""
    match = re.fullmatch(r'(\d+\.\d+\.\d+)-(alpha|beta|rc)\.(\d+)', version)
    if not match:
        return version
    release, stage, number = match.groups()
    return release + {'alpha': 'a', 'beta': 'b', 'rc': 'rc'}[stage] + number


def check_versions(root):
    ui = root / 'ui'
    shell = root / 'windows/src-tauri'
    version = json.loads((ui / 'package.json').read_text(encoding='utf-8'))['version']
    lock = json.loads((ui / 'package-lock.json').read_text(encoding='utf-8'))
    manifest = tomllib.loads((shell / 'Cargo.toml').read_text(encoding='utf-8'))
    cargo_lock = tomllib.loads((shell / 'Cargo.lock').read_text(encoding='utf-8'))
    crates = [item['version'] for item in cargo_lock['package']
              if item['name'] == 'fulminate' and 'source' not in item]
    tree = ast.parse((root / 'Application/sidecar/app.py').read_text(encoding='utf-8-sig'))
    sidecar = [ast.literal_eval(arg.value) for node in ast.walk(tree)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
               and node.func.id == 'FastAPI' for arg in node.keywords if arg.arg == 'version']
    values = {
        'UI lock': [lock['version'], lock['packages']['']['version']],
        'Rust manifest': [manifest['package']['version']],
        'Rust lock': crates,
        'Desktop configuration': [json.loads((shell / 'tauri.conf.json').read_text(encoding='utf-8'))['version']],
        'sidecar': sidecar,
    }
    for name, actual in values.items():
        count = 2 if name == 'UI lock' else 1
        expected = python_version(version) if name == 'sidecar' else version
        if actual != [expected] * count:
            raise ValueError(f'{name} version differs from ui/package.json ({version})')
    for directory, crate in (('windows/first-time-setup', 'first-time-setup'),
                             ('packages/standalone-reco/desktop', 'fulminate-reco')):
        for filename, section in (('Cargo.toml', 'manifest'), ('Cargo.lock', 'lock')):
            path = root / directory / filename
            if not path.is_file():
                continue
            data = tomllib.loads(path.read_text(encoding='utf-8'))
            actual = [data['package']['version']] if section == 'manifest' else [
                item['version'] for item in data['package'] if item['name'] == crate and 'source' not in item]
            if actual != [version]:
                raise ValueError(f'{directory}/{filename} version differs from ui/package.json')
    for filename in ('packages/pypi/pyproject.toml', 'CITATION.cff', 'codemeta.json',
                     'scripts/public-overlay/ui/package.json'):
        path = root / filename
        if not path.is_file():
            continue
        text = path.read_text(encoding='utf-8')
        if path.suffix == '.toml':
            actual = tomllib.loads(text)['project']['version']
        elif path.suffix == '.cff':
            match = re.search(r'^version:\s*"?([^"\s]+)', text, re.M)
            if match is None:
                raise ValueError(f'{filename} has no version')
            actual = match.group(1)
        else:
            actual = json.loads(text)['version']
        semver_files = {'scripts/public-overlay/ui/package.json'}
        expected = version if filename in semver_files else python_version(version)
        if actual != expected:
            raise ValueError(f'{filename} version differs from ui/package.json')
    marketplace = root / '.claude-plugin/marketplace.json'
    if marketplace.is_file():
        # Each plugin entry carries its own SemVer; there is no separate plugin.json.
        for entry in json.loads(marketplace.read_text(encoding='utf-8')).get('plugins', []):
            if entry.get('version') != version:
                raise ValueError(f".claude-plugin/marketplace.json plugin {entry.get('name')} version differs from ui/package.json")
    # The legacy Reco skill is generated from this canonical skill at packaging time.
    for skill in (root / 'plugins/fulminate-reco/skills/fulminate-reco/SKILL.md',):
        if skill.is_file() and f'engine-requirement: "fulminate=={python_version(version)}"' not in skill.read_text(encoding='utf-8'):
            raise ValueError(f'{skill.relative_to(root).as_posix()} engine requirement differs from ui/package.json')
    return version


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    try:
        print('Release version:', check_versions(parser.parse_args().root))
    except (OSError, ValueError, KeyError, SyntaxError) as error:
        parser.exit(1, f'Build version check failed: {error}\n')
