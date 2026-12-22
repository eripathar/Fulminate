"""Fail-closed dependency audit for the packager and the public release."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

from release_dependency_inventory import normalize, parse_lock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIELDS = ('ecosystem', 'advisory', 'package', 'version', 'scope')
REASONS = {'non-exploitable', 'mitigated-exposure', 'accepted-residual-risk'}


class AuditError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def load_json(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), 'Duplicate JSON key')
        return result
    return json.loads(raw, object_pairs_hook=unique)


def exceptions(rows, today):
    require(isinstance(rows, list), 'Exception register must be a list')
    seen, active = set(), set()
    for row in rows:
        fields = set(FIELDS) | {'evidence', 'approver', 'expires', 'reason'}
        require(isinstance(row, dict) and set(row) == fields
                and all(isinstance(v, str) and v.strip() == v and v for v in row.values()),
                'Invalid exception fields')
        require(row['ecosystem'] in {'python', 'npm', 'rust'} and row['reason'] in REASONS,
                'Invalid exception ecosystem or reason')
        for field in FIELDS[:4]:
            identifier(row[field])
        require(re.fullmatch(r'[A-Za-z0-9@._/+!-]+', row['scope']), 'Invalid exception scope')
        expiry = date.fromisoformat(row['expires'])
        require(expiry.isoformat() == row['expires'], 'Expiry must use YYYY-MM-DD')
        key = tuple(row[field] for field in FIELDS)
        require(key not in seen, 'Duplicate exception')
        seen.add(key)
        if today < expiry:
            active.add(key)
    return active


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9@._/+!-]+', value),
            'Invalid identifier in audit data')
    return value


def run(command, cwd, timeout=300, env=None):
    # File-backed streams avoid waiting on pipes inherited by scanner subprocesses.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            result = subprocess.run(command, cwd=cwd, env=env, timeout=timeout,
                                    stdout=stdout, stderr=stderr)
        except subprocess.TimeoutExpired:
            raise TimeoutError('Scanner timed out') from None
        stdout.seek(0)
        return subprocess.CompletedProcess(command, result.returncode, stdout.read().decode('utf-8', errors='replace'))


def audit_json(command, cwd, env=None):
    result = run(command, cwd, env=env)
    require(result.returncode in (0, 1), f'Scanner exited with status {result.returncode}')
    report = load_json(result.stdout)
    require(isinstance(report, dict) and 'error' not in report, 'Scanner returned an error report')
    return result.returncode, report


def python_findings(report, pins, scope):
    observed, findings = {}, set()
    require(isinstance(report['dependencies'], list), 'Invalid Python dependency report')
    for row in report['dependencies']:
        name = normalize(identifier(row['name']))
        require(name not in observed and isinstance(row['vulns'], list),
                'Duplicate Python dependency or invalid findings')
        version = identifier(row['version'])
        observed[name] = version
        for advisory in row['vulns']:
            findings.add(('python', identifier(advisory['id']), name, version, scope))
    require(observed == {name: pin['version'] for name, pin in pins.items()},
            'Python audit did not cover every exact lock pin')
    return findings


def npm_inventory(lock, manifest):
    packages = lock['packages']
    require(lock['lockfileVersion'] == 3 and isinstance(packages, dict) and len(packages) > 1,
            'Expected a populated npm v3 lock')
    root = packages['']
    for key in ('name', 'version', 'dependencies', 'devDependencies', 'optionalDependencies',
                'peerDependencies'):
        require(root.get(key) == manifest.get(key), f'npm manifest differs from lock: {key}')
    for path, item in packages.items():
        if not path:
            continue
        identifier(path)
        identifier(item['version'])
        require(path.startswith('node_modules/') and item['resolved'].startswith('https://')
                and re.fullmatch(r'sha(1|256|384|512)-[A-Za-z0-9+/]+=*', item['integrity']),
                'npm lock contains an unsupported or unhashed dependency')
    return packages


def npm_findings(report, packages):
    rows = report['vulnerabilities']
    counts = report['metadata']['vulnerabilities']
    require(report['auditReportVersion'] == 2 and isinstance(rows, dict)
            and type(counts['total']) is int and counts['total'] == len(rows),
            'Incomplete or unsupported npm report')
    # Propagated findings reference another row. Every such chain must reach a real advisory.
    def reaches_advisory(name, seen):
        if name in seen or name not in rows:
            return False
        return any(isinstance(item, dict) or reaches_advisory(item, seen | {name})
                   for item in rows[name]['via'])

    findings = set()
    for name, row in rows.items():
        identifier(name)
        require(row['name'] == name and isinstance(row['nodes'], list) and row['nodes']
                and isinstance(row['via'], list) and row['via']
                and all(isinstance(via, (str, dict)) for via in row['via'])
                and all(not isinstance(via, str) or via in rows for via in row['via'])
                and reaches_advisory(name, set()), 'Invalid npm advisory chain')
        for node in row['nodes']:
            require(node.rsplit('node_modules/', 1)[-1] == name, 'npm finding does not match lock path')
            version = identifier(packages[node]['version'])
            for advisory in row['via']:
                if isinstance(advisory, dict):
                    require(type(advisory['source']) is int and advisory['source'] > 0
                            and advisory['name'] == name, 'Invalid npm advisory')
                    findings.add(('npm', str(advisory['source']), name, version, node))
    return findings


def rust_inventory(lock, local_package='fulminate'):
    require(lock['version'] == 4 and isinstance(lock['package'], list), 'Unsupported Cargo lock')
    pins = set()
    for item in lock['package']:
        name, version = identifier(item['name']), identifier(item['version'])
        source = item.get('source')
        require((source == 'registry+https://github.com/rust-lang/crates.io-index'
                 and re.fullmatch(r'[a-f0-9]{64}', item.get('checksum', '')))
                or (source is None and name == local_package), 'Unsupported or unhashed Cargo dependency')
        require((name, version) not in pins, 'Duplicate Cargo lock package')
        pins.add((name, version))
    require(len(pins) > 1, 'Empty Cargo dependency inventory')
    return pins


def rust_findings(report, pins):
    section = report['vulnerabilities']
    rows = section['list']
    require(isinstance(rows, list) and type(section['count']) is int
            and section['count'] == len(rows) and section['found'] is bool(rows)
            and report['lockfile']['dependency-count'] == len(pins), 'Incomplete Cargo audit report')
    findings = set()
    for row in rows:
        package = row['package']
        name, version = identifier(package['name']), identifier(package['version'])
        require((name, version) in pins and row['advisory']['package'] == name,
                'Rust finding does not match lock')
        findings.add(('rust', identifier(row['advisory']['id']), name, version, 'Cargo.lock'))
    return findings


def verify_version(command, expected, cwd, env=None):
    version = run([*command, '--version'], cwd, timeout=30, env=env)
    require(version.returncode == 0 and version.stdout.strip().split()[-1:] == [expected],
            f'Expected scanner version {expected}')


def scan_python(path, versions):
    pins = parse_lock(path)
    if path.name == 'bootstrap.txt':
        bootstrap = load_json((path.parent / 'profiles.json').read_bytes())['bootstrap']
        require(pins == {'pip': {'version': bootstrap['version'], 'hashes': {bootstrap['sha256']}}},
                'Python bootstrap pin differs from the build manifest')
    command = [sys.executable, '-I', '-m', 'pip_audit']
    verify_version(command, versions['pip-audit'], ROOT)
    code, report = audit_json([*command, '--strict', '--no-deps', '--disable-pip', '--format=json',
                               '--progress-spinner=off', '-r', str(path)], ROOT)
    findings = python_findings(report, pins, path.name)
    require(code == bool(findings), 'Python audit status disagrees with findings')
    return findings


def scan_npm(path, versions):
    packages = npm_inventory(load_json(path.read_bytes()),
                             load_json(path.with_name('package.json').read_bytes()))
    cli = os.environ.get('FULMINATE_AUDIT_NPM_CLI')
    command = ['node', cli] if cli else [shutil.which('npm.cmd' if os.name == 'nt' else 'npm') or 'npm']
    verify_version(command, versions['npm'], path.parent)
    code, report = audit_json([*command, 'audit', '--json', '--package-lock-only',
                               '--include=prod', '--include=dev', '--include=optional',
                               '--include=peer', '--audit-level=info'], path.parent)
    findings = npm_findings(report, packages)
    require(code == bool(findings), 'npm audit status disagrees with findings')
    return findings


def scan_rust(path, versions):
    manifest = tomllib.loads(path.with_name('Cargo.toml').read_text(encoding='utf-8'))
    local_package = manifest['package']
    pins = rust_inventory(tomllib.loads(path.read_text(encoding='utf-8')), local_package['name'])
    require((local_package['name'], local_package['version']) in pins, 'Cargo manifest differs from lock')
    with tempfile.TemporaryDirectory(prefix='fulminate-rust-audit-') as directory:
        # Exclude per-user and repository audit config, including ignore lists.
        environment = {**os.environ, 'CARGO_HOME': directory}
        command = [shutil.which('cargo-audit') or 'cargo-audit', 'audit']
        verify_version(command, versions['cargo-audit'], directory, environment)
        code, report = audit_json([*command, '--json', '--file', str(path)], directory, environment)
        findings = rust_findings(report, pins)
        require(code == bool(findings), 'Cargo audit status disagrees with findings')
        return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--python-lock', type=Path, help='Audit the input lock for a Windows app build.')
    mode.add_argument('--release', action='store_true', help='Audit all public release source locks.')
    mode.add_argument('--resolved-python', action='append', type=Path,
                      metavar='LOCK', help='Audit exact hash-pinned Python inventories from verified artifacts.')
    args = parser.parse_args()
    versions = load_json((HERE / 'release-audit-versions.json').read_bytes())
    approved = exceptions(load_json((HERE / 'release-audit-exceptions.json').read_bytes()),
                          datetime.now(timezone.utc).date())
    if args.release:
        jobs = [(name, ROOT / 'requirements/constraints' / name, scan_python)
                for name in ('core.txt', 'core-mcp-server.txt', 'bootstrap.txt')]
        jobs += [('Standalone Reco Python', ROOT / 'packages/standalone-reco/requirements.lock', scan_python),
                 ('npm', ROOT / 'ui/package-lock.json', scan_npm)]
        jobs += [(name, ROOT / name / 'Cargo.lock', scan_rust)
                 for name in ('windows/src-tauri', 'windows/first-time-setup', 'packages/standalone-reco/desktop')]
    elif args.resolved_python:
        jobs = [(path.name, path.resolve(), scan_python) for path in args.resolved_python]
    else:
        jobs = [('Python profile', args.python_lock.resolve(), scan_python),
                ('Python bootstrap', ROOT / 'requirements/constraints/bootstrap.txt', scan_python),
                ('npm', ROOT / 'ui/package-lock.json', scan_npm),
                ('Rust', ROOT / 'windows/src-tauri/Cargo.lock', scan_rust)]
    failed = False
    resolved_results = {}
    for label, path, scan in jobs:
        try:
            digest = hashlib.sha256(path.read_bytes()).digest()
            if args.resolved_python:
                pins = frozenset((name, pin['version']) for name, pin in parse_lock(path).items())
                if pins not in resolved_results:
                    resolved_results[pins] = scan(path, versions)
                findings = {(*finding[:4], path.name) for finding in resolved_results[pins]}
            else:
                findings = scan(path, versions)
            require(hashlib.sha256(path.read_bytes()).digest() == digest, 'Lock changed during audit')
        except (OSError, TimeoutError, KeyError, TypeError, ValueError, AttributeError) as error:
            # Native output and invalid report fields may contain registry credentials.
            detail = str(error) if type(error) in (AuditError, TimeoutError) else ''
            print(f'Scanner failure [{label}] ({type(error).__name__})'
                  + (f': {detail}' if detail and not isinstance(error, json.JSONDecodeError) else ''),
                  flush=True)
            failed = True
            continue
        for finding in sorted(findings):
            status = 'Approved exception' if finding in approved else 'Unresolved vulnerability'
            print(f'{status} [{label}]: {" ".join(finding)}', flush=True)
        print(f'Audit completed [{label}]: {len(findings)} finding(s)', flush=True)
        failed |= bool(findings - approved)
    return int(failed)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, KeyError, TypeError, ValueError) as error:
        sys.exit(f'Scanner setup failure ({type(error).__name__}): check audit configuration and register.')
