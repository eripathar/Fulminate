"""Check bundled release inputs before compiling or creating a stage."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from devscripts.generate_third_party_licenses import LEGAL, cargo_packages, extract_microsoft_terms, normalize, parse_notice
from devscripts.release_dependency_inventory import (
    matching_profiles, notice_coverage, production_npm_packages, profile_matches, selected_inventory,
    selected_requirements,
)


def missing_coverage(records, ecosystem, packages):
    return [
        f'Missing coverage: {ecosystem} {normalize(name)}=={version}. '
        'Generate and review an updated candidate notice.'
        for name, version in packages
        if (ecosystem, normalize(name), version) not in records
    ]


def preflight(root, lock, modules):
    try:
        notice = (root / LEGAL[1]).read_text(encoding='utf-8')
        records = parse_notice(notice)
    except (OSError, ValueError) as error:
        return [f'Public notice unreadable or invalid: {error}']

    blockers = []
    if not extract_microsoft_terms(notice):
        blockers.append('Bundled Microsoft runtime requires applicable licence terms in the public notice')
    try:
        manifest = json.loads((root / 'requirements/constraints/profiles.json').read_text(encoding='utf-8'))
        if not profile_matches(lock, selected_requirements(root, modules), manifest):
            blockers.append('Selected modules do not match a supported Python lock profile')
        selected_inventory(root, lock)
        blockers.extend(notice_coverage(root, records))
    except (OSError, ValueError, KeyError, TypeError) as error:
        blockers.append(f'Python inventory invalid: {error}')
    try:
        packages = production_npm_packages(root)
        blockers.extend(missing_coverage(records, 'npm', ((name, version) for _, name, version, _ in packages)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        blockers.append(f'npm inventory invalid: {error}')
    try:
        packages = cargo_packages(root)
        if not packages:
            raise ValueError('The Windows dependency graph is empty')
        blockers.extend(missing_coverage(records, 'cargo', ((p['name'], p['version']) for p in packages)))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        blockers.append(f'Cargo inventory unavailable: {error}')
    return list(dict.fromkeys(blockers))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--lock', type=Path, help='Use this lock instead of resolving it from the selected modules')
    parser.add_argument('--modules', default='', help='Comma-separated selected module IDs')
    args = parser.parse_args(argv)
    modules = args.modules.split(',') if args.modules else []
    lock = args.lock
    if lock is None:
        constraints = args.root / 'requirements/constraints'
        try:
            manifest = json.loads((constraints / 'profiles.json').read_text(encoding='utf-8'))
            requirements = selected_requirements(args.root, modules)
            matches = matching_profiles(requirements, manifest)
            if len(matches) != 1:
                raise ValueError('Selected modules do not match one supported Python lock profile')
            lock = constraints / matches[0]['lock_file']
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f'Preflight blocker: Python inventory invalid: {error}')
            return 1
    blockers = preflight(args.root, lock, modules)
    for blocker in blockers:
        print(f'Preflight blocker: {blocker}')
    return int(bool(blockers))


if __name__ == '__main__':
    raise SystemExit(main())
