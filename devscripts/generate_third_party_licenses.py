"""Explicit notice regeneration and shared fail-closed release checks, stdlib only."""
from __future__ import annotations
import argparse
import sys
import base64
import csv
import hashlib
import json
import re
import subprocess
import io
import tarfile
import tomllib
import fnmatch
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from devscripts.release_dependency_inventory import (
    selected_inventory, notice_coverage, verify_generation_inventory, wheel_notice_evidence, verify_recorded_notice,
    production_npm_packages, profile_matches, selected_requirements,
)
from devscripts.release_native_evidence import (
    python_archive_evidence, microsoft_evidence, pip_launcher_template,
    launcher_evidence,
)
LEGAL = ('LICENSE', 'THIRD_PARTY_LICENSES.md', 'PRIVACY.md', 'DISCLAIMER.md')
DATEUTIL_LICENSE_SHA256 = 'ba00f51a0d92823b5a1cde27d8b5b9d2321e67ed8da9bc163eff96d5e17e577e'
NATIVE = {'.dll', '.exe', '.pyd', '.so', '.dylib', '.node'}


def text_files(directory):
    if not directory.is_dir():
        return []
    files = []
    for p in sorted(directory.iterdir()):
        if p.is_file() and re.match(r'(?i)^(licen[cs]e|copying|notice|authors|copyright|third.?party)', p.name):
            files.append(p)
        elif p.is_dir() and re.match(r'(?i)^(licen[cs]es?|legal|third.party.licen[cs]es?)$', p.name):
            files.extend(x for x in sorted(p.rglob('*')) if x.is_file()
                         and '__pycache__' not in x.parts and x.suffix.lower() not in {'.pyc', '.pyo'})
    return files


def evidence(directory):
    result = []
    for p in text_files(directory):
        raw = p.read_bytes()
        if b'\0' in raw:
            raise ValueError('Non-text legal evidence requires review: ' + str(p))
        try:
            value = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            value = raw.decode('cp1252')
        result.append((p.relative_to(directory).as_posix(), value.replace('\r\n', '\n').strip()))
    return result


def evidence_single(path):
    raw = path.read_bytes()
    if b'\0' in raw:
        raise ValueError('Non-text legal evidence: ' + str(path))
    try:
        value = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        value = raw.decode('cp1252')
    return [(path.name, value.replace('\r\n', '\n').strip())]


def cargo_packages(root):
    raw = subprocess.check_output(['cargo', 'metadata', '--locked', '--format-version', '1',
        '--filter-platform', 'x86_64-pc-windows-msvc', '--manifest-path', str(root / 'windows/src-tauri/Cargo.toml')], encoding='utf-8')
    graph = json.loads(raw)
    selected = {n['id'] for n in graph['resolve']['nodes']}
    return [p for p in graph['packages'] if p['id'] in selected and p['id'] not in graph['workspace_members']]


def source_evidence(eco, name, version, directory, root=ROOT, checksum=None):
    """Verify public archives against actual package files; never trust notice URLs."""
    def download(url, checksum=None):
        with urllib.request.urlopen(url, timeout=30) as response:
            raw = response.read()
        if checksum and digest(raw) != checksum:
            raise ValueError('Public source archive checksum mismatch')
        return raw
    def unpack(raw):
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            return {m.name.split('/', 1)[1]: archive.extractfile(m).read()
                    for m in archive.getmembers() if m.isfile() and '/' in m.name}
    result = dict(source_status='unresolved')
    try:
        if eco == 'python':
            metadata = json.loads(download(f'https://pypi.org/pypi/{name}/{version}/json'))
            if normalize(metadata['info']['name']) != normalize(name) or metadata['info']['version'] != version:
                raise ValueError('Public source version mismatch')
            source = next(x for x in metadata['urls'] if x['packagetype'] == 'sdist')
            raw = download(source['url'], source['digests']['sha256'])
            upstream = unpack(raw)
            result.update(source_url=source['url'], source_sha256=digest(raw))
            site = directory.parent
            wheel_metadata = directory / 'WHEEL'
            tags = re.findall(r'^Tag: (.+)$', wheel_metadata.read_text(), re.M) if wheel_metadata.exists() else []
            for wheel in metadata['urls']:
                if wheel['packagetype'] != 'bdist_wheel':
                    continue
                if tags and not any(wheel['filename'].endswith('-' + tag + '.whl') for tag in tags):
                    continue
                raw = download(wheel['url'], wheel['digests']['sha256'])
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    files = {p: archive.read(p) for p in archive.namelist()
                             if not p.endswith('/') and '.dist-info/' not in p}
                policy = (root / 'build/pre-alpha/shipping-policy.ps1').read_text()
                groups = [re.search(r'ShippingExcluded' + kind + r'\s*=\s*@\((.*?)\)', policy, re.S)
                          for kind in ('Directories', 'Files')]
                directories, patterns = [re.findall(r"'([^']+)'", group[1]) for group in groups]
                files = {p: value for p, value in files.items()
                         if not any(part.lower() in {d.lower() for d in directories} for part in Path(p).parts[:-1])
                         and not any(fnmatch.fnmatchcase(Path(p).name.lower(), pattern.lower()) for pattern in patterns)}
                if not files or any(not (site / p).is_file() or (site / p).read_bytes() != value
                                    for p, value in files.items()):
                    continue
                roots = {p.split('/')[0] for p in files if '/' in p}
                local = {p.relative_to(site).as_posix() for package in roots
                         for p in (site / package).rglob('*') if p.is_file()
                         and '__pycache__' not in p.parts and p.suffix not in ('.pyc', '.pyo')
                         and not any(part.lower() in {d.lower() for d in directories} for part in p.relative_to(site).parts[:-1])
                         and not any(fnmatch.fnmatchcase(p.name.lower(), pattern.lower()) for pattern in patterns)}
                if local - files.keys():
                    continue
                changed = [p for p, value in files.items() if Path(p).suffix.lower() not in NATIVE
                           and upstream.get(p, upstream.get('src/' + p, b'\0')).replace(b'\r\n', b'\n')
                           != value.replace(b'\r\n', b'\n')]
                result.update(wheel_url=wheel['url'], wheel_sha256=digest(raw),
                              modified_files=sorted(changed))
                if changed:
                    result['modified_source_url'] = wheel['url']
                break
            else:
                raise ValueError('Installed files do not match an official wheel')
        elif eco == 'cargo':
            url = f'https://static.crates.io/crates/{name}/{name}-{version}.crate'
            if not checksum:
                raise ValueError('Cargo lock checksum is missing')
            raw = download(url, checksum)
            files = unpack(raw)
            if not files or any(not (directory / p).is_file() or (directory / p).read_bytes() != value
                                for p, value in files.items()):
                raise ValueError('Cargo source differs from published crate')
            local = {p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file()}
            if local - files.keys() - {'.cargo-ok', '.cargo-checksum.json'}:
                raise ValueError('Cargo source contains unpublished files')
            result.update(source_url=url, source_sha256=digest(raw), modified_files=[])
        else:
            raise ValueError('MPL source verification is unsupported for this ecosystem')
        result['source_status'] = 'verified'
    except (OSError, ValueError, KeyError, TypeError, StopIteration, tarfile.TarError, zipfile.BadZipFile):
        # Inaccessible, changed or unknown source remains a release blocker.
        result['source_status'] = 'unresolved'
    return result


def collect(root, stage, fetch=False):
    components = []
    def add(eco, name, version, license_id, directory, extra=()):
        components.append(dict(ecosystem=eco, name=name, version=version,
            license=license_id or 'Unknown',
            evidence=[(src, text.replace('\r\n', '\n').replace('\r', '\n').strip())
                      for src, text in evidence(directory) + list(extra)],
            basis='staged' if eco in ('python', 'runtime') else 'conservative'))
        if is_mpl(license_id or ''):
            checksum = None
            if eco == 'cargo':
                packages = tomllib.loads((root / 'windows/src-tauri/Cargo.lock').read_text())['package']
                checksum = next((p.get('checksum') for p in packages if p['name'] == name
                                 and p['version'] == version
                                 and p.get('source') == 'registry+https://github.com/rust-lang/crates.io-index'), None)
            components[-1].update(source_evidence(eco, name, version, directory, root, checksum))
    site = stage / 'python/Lib/site-packages'
    for info in sorted(site.glob('*.dist-info')):
        fields = Parser().parsestr((info / 'METADATA').read_text(encoding='utf-8'))
        declared = fields['License-Expression'] or fields['License']
        if not declared:
            declared = '; '.join(c for c in fields.get_all('Classifier', []) if c.startswith('License ::'))
        extra = []
        for rel in fields.get_all('License-File', []):
            path = info / rel
            if not path.is_file():
                path = info / 'licenses' / rel
            if not path.is_file() or info.resolve() not in path.resolve().parents:
                raise ValueError('Declared licence file is missing or outside distribution metadata: ' + str(path))
            if path not in text_files(info):
                extra.extend(evidence_single(path))
        record = info / 'RECORD'
        if record.exists():
            with record.open(encoding='utf-8', newline='') as stream:
                for row in csv.reader(stream):
                    rel = row[0]
                    path = (site / rel).resolve()
                    if path.is_file() and site.resolve() in path.parents and re.match(r'(?i)^(licen[cs]e|copying|notice|copyright|third.?party)', path.name):
                        if info.resolve() not in path.parents:
                            verify_recorded_notice(site, row)
                            extra.extend((rel + ':' + source, text) for source, text in evidence_single(path))
        if not evidence(info) and not extra and fetch:
            metadata = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/{fields['Name']}/{fields['Version']}/json", timeout=30))
            source = next((x for x in metadata['urls'] if x['packagetype'] == 'sdist'), None)
            if source is None:
                extra.extend(wheel_notice_evidence(root, stage, info, fields, lambda url: urllib.request.urlopen(url, timeout=60).read()))
            else:
                raw = urllib.request.urlopen(source['url'], timeout=30).read()
                if digest(raw) != source['digests']['sha256']:
                    raise ValueError('Upstream source checksum mismatch')
                with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                    for member in archive.getmembers():
                        if member.isfile() and re.match(r'(?i)^(licen[cs]e|copying|notice|copyright)', Path(member.name).name):
                            extra.append((source['url'] + '#' + member.name, archive.extractfile(member).read().decode('utf-8').strip()))
            if not extra and fields['Name'].lower() == 'loguru' and fields['Version'] == '0.7.3':
                url = 'https://raw.githubusercontent.com/Delgan/loguru/0.7.3/LICENSE'
                extra.append((url, urllib.request.urlopen(url, timeout=30).read().decode().strip()))
        if (normalize(fields['Name']), fields['Version'], declared) == ('python-dateutil', '2.9.0.post0', 'Dual License'):
            texts = evidence(info) + extra
            if any(digest(value.encode()) == DATEUTIL_LICENSE_SHA256 for _, value in texts):
                declared = 'BSD-3-Clause'
        add('python', fields['Name'], fields['Version'], declared, info, extra)
        if normalize(fields['Name']) == 'pip':
            vendor = site / 'pip/_vendor'
            manifest = vendor / 'vendor.txt'
            bundled = []
            if vendor.is_dir() and not manifest.is_file():
                raise ValueError('pip bundled dependency versions are missing')
            if manifest.exists():
                for name, version in re.findall(r'^\s*([\w.-]+)==([^\s#]+)', manifest.read_text(), re.M):
                    notices = evidence(vendor / name.replace('-', '_'))
                    notices += [(source, text) for source, text in components[-1]['evidence']
                                if name.replace('-', '_') in Path(source).parts]
                    if any('Mozilla Public License' in text for _, text in notices):
                        bundled.append(dict(name=name, version=version, license='MPL-2.0'))
            if bundled:
                components[-1]['bundled_mpl'] = bundled
                components[-1].update(source_evidence('python', fields['Name'], fields['Version'], info, root))
    for p in cargo_packages(root):
        directory = Path(p['manifest_path']).parent
        extra = []
        if p.get('license_file'):
            declared_file = directory / p['license_file']
            if not declared_file.is_file():
                raise ValueError('Cargo declared licence file is missing: ' + str(declared_file))
            if declared_file not in text_files(directory):
                extra.extend(evidence_single(declared_file))
        if not evidence(directory) and fetch:
            vcs = json.loads((directory / '.cargo_vcs_info.json').read_text())
            if p['name'] == 'alloc-stdlib' and (vcs['git']['sha1'] != '0a81fd6928ea3b33c8cd484aa4575d50ffb98012' or p['license'] != 'BSD-3-Clause'):
                raise ValueError('alloc-stdlib release provenance changed')
            repo = p['repository'].removesuffix('.git').replace('https://github.com/', 'https://raw.githubusercontent.com/')
            for filename in ('LICENSE', 'LICENCE', 'LICENSE-MIT', 'LICENSE-APACHE', 'LICENSE.txt', 'COPYING'):
                url = repo + '/' + vcs['git']['sha1'] + '/' + filename
                try:
                    value = urllib.request.urlopen(url, timeout=30).read().decode().strip()
                except urllib.error.HTTPError as error:
                    if error.code == 404:
                        continue
                    raise
                extra.append((url, value))
                if p['name'] == 'alloc-stdlib' and digest(value.encode()) != '6c91ec82929f91ffa341a9928e5c98b44767c6a1bb8d7789edad88d3fa5681af':
                    raise ValueError('alloc-stdlib parent BSD-3-Clause evidence changed')
            if not extra and p['name'] == 'selectors' and p['license'] == 'MPL-2.0':
                header = (directory / 'lib.rs').read_text().split('*/', 1)[0] + '*/'
                if 'Mozilla Public' not in header:
                    raise ValueError('selectors source licence declaration missing')
                url = 'https://www.mozilla.org/media/MPL/2.0/index.815ca599c9df.txt'
                extra = [('lib.rs source licence declaration', header),
                         (url, urllib.request.urlopen(url, timeout=30).read().decode().strip())]
        add('cargo', p['name'], p['version'], p['license'], directory, extra)
    for rel, name, version, license_id in production_npm_packages(root):
        add('npm', name, version, license_id, root / 'ui' / rel)
    runtime = stage / 'python/python.exe'
    version = subprocess.check_output([str(runtime), '-I', '-S', '-c',
        'import sys; print(".".join(map(str, sys.version_info[:3])))'], encoding='utf-8').strip()
    add('runtime', 'CPython', version, 'PSF-2.0', stage / 'python')
    return components
def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_mpl(license_id):
    return license_id.strip() == 'MPL-2.0'


def component_key(component):
    return (component['ecosystem'], normalize(component['name']), str(component['version']))


def readable_license(label):
    return (label or 'Unknown').strip().splitlines()[0].replace('|', r'\|')


def notice_file(source):
    basename = Path(source.split('#')[-1]).name.lower()
    return bool(re.search(r'(notice|copyright|authors|third[-_. ]?party|3rd[-_. ]?party)', basename))


def safe_fence(value):
    # Choose a fence that cannot appear anywhere within upstream text.
    largest = max((len(run) for run in re.findall(r'`+', value)), default=0)
    return '`' * max(3, largest + 1)


def markdown_licenses(components, microsoft_terms=''):
    """Publish human-readable Markdown; use only the displayed content as validation evidence."""
    components = sorted(components, key=lambda x: (x['ecosystem'], normalize(x['name']), x['version']))
    if not components:
        raise ValueError('No components selected')
    # Deduplicate *identical* upstream documents while preserving their complete contents.
    blocks = {}  # digest -> {text, kind, used_by, filenames, category}
    for c in components:
        key = component_key(c)
        if not c['evidence'] or not c['license'] :
            raise ValueError('Missing upstream license evidence: ' + repr(key))
        for source, value in c['evidence']:
            if not value.strip():
                continue
            sha = digest(value.encode('utf-8'))
            block = blocks.setdefault(sha, {
                'value': value, 'kind': 'notice' if notice_file(source) else 'license',
                'used_by': set(), 'sources': set(), 'licences': set(),
            })
            # Treat identical licence/notice text as a licence if either origin says licence.
            if not notice_file(source) or all(notice_file(src) for src, _ in c['evidence']):
                block['kind'] = 'license'
            block['used_by'].add(key)
            block['sources'].add(source)
            block['licences'].add(readable_license(c['license']))
    if not blocks:
        raise ValueError('No nonempty upstream legal texts')
    # Short deterministic IDs keep hashes out of public notices.
    by_kind = {'license': [], 'notice': []}
    for sha, block in sorted(blocks.items(), key=lambda x: (x[1]['kind'], sorted(x[1]['licences'])[0], x[0])):
        by_kind[block['kind']].append(sha)
    for kind in by_kind:
        for n, sha in enumerate(by_kind[kind], 1):
            blocks[sha]['id'] = f'{kind}-{n:04}'
    for c in components:
        sha_license, sha_notice = [], []
        for _, value in c['evidence']:
            if not value.strip():
                continue
            sha = digest(value.encode('utf-8'))
            target = sha_license if blocks[sha]['kind'] == 'license' else sha_notice
            if sha not in target:
                target.append(sha)
        c['_license_refs'] = sorted(sha_license)
        c['_notice_refs'] = sorted(sha_notice)
        if not c['_license_refs']:
            raise ValueError('No full upstream licence text (only notices): ' + repr(component_key(c)))
    lines = [
        '# Third-Party Licenses', '',
        '**Fulminate - Windows Distribution**', '',
        '## 1. Overview', '',
        'Fulminate includes third-party software. This document contains the applicable '
        'license texts, copyright statements, acknowledgements and source-information references.', '',
        'Python and runtime entries reflect the selected staged application. '
        'Rust and frontend entries include conservative Windows dependency candidates.', '',
        '## 2. Third-Party Components', '',
    ]
    groups = [
        ('Python & Runtime', ('runtime', 'python')),
        ('Rust Libraries', ('cargo',)),
        ('Frontend Libraries', ('npm',)),
        ('Native Components', ('native', 'dll')),
    ]
    for group_label, ecosystems in groups:
        rows = [c for c in components if c['ecosystem'] in ecosystems]
        if not rows and group_label != 'Native Components':
            continue
        lines.extend([f'### {group_label}', '', '| Component | Version | License |',
                      '|---|---|---|'])
        for c in rows:
            label = c['name'].replace('|', r'\|')
            if c['_notice_refs']:
                first_notice = blocks[c['_notice_refs'][0]]['id']
                label += f' ([notices](#{first_notice}))'
            first_license = blocks[c['_license_refs'][0]]['id']
            lic_name = readable_license(c['license'])
            lines.append(f"| {label} | {c['version']} | [{lic_name}](#{first_license}) |")
        if group_label == 'Native Components':
            lines.extend(['| Microsoft Visual C++ Runtime | 14.51 | [Microsoft terms](#microsoft-runtime-terms) |',
                          '| Microsoft Visual C++ Runtime | 14.40 | [Microsoft terms](#microsoft-runtime-terms) |'])
        lines.append('')
    def append_blocks(kind, heading):
        lines.extend([heading, ''])
        for sha in by_kind[kind]:
            block = blocks[sha]
            anchor = block['id']
            display_owners = sorted(block['used_by'])
            is_shared = len(display_owners) > 1
            label = (sorted(block['licences'])[0] if kind == 'license' else 'Third-party notices')
            if is_shared:
                label += ' — shared upstream text'
            else:
                _, one_name, one_version = display_owners[0]
                label += f' — {one_name} {one_version}'
            files = ', '.join(f'`{x}`' for x in sorted(block['sources']))
            holders = ', '.join(f'`{eco}:{name}@{version}`' for eco, name, version in sorted(block['used_by']))
            lines.extend([
                f'<a id="{anchor}"></a>',
                f'### {label}', '',
                f'**Applies to:** {holders}', '',
                f'**Source file(s):** {files}', '',
                safe_fence(block['value']) + 'text', block['value'], safe_fence(block['value']), '',
            ])
    append_blocks('license', '## 3. License Texts')
    append_blocks('notice', '## 4. Copyright & Third-Party Notices')
    lines.extend(['## 5. Source Availability & Special Terms', ''])
    for c in components:
        requires = is_mpl(c['license']) or bool(c.get('bundled_mpl')) or obligation(c['license']) == 'unresolved'
        if not requires:
            continue
        eco, name, version = component_key(c)
        lines.extend([f'### {c["name"]} {version}', '',
                      f'**Component:** `{eco}:{name}@{version}`', '',
                      f'**License:** {readable_license(c["license"])}', ''])
        if c.get('source_url'):
            lines.extend([f'**Corresponding source:** {c["source_url"]}', ''])
        else:
            lines.extend(['**Corresponding source:** Not verified for this distribution.', ''])
        if c.get('wheel_url'):
            lines.extend([f'**Source distribution / wheel:** {c["wheel_url"]}', ''])
        if c.get('modified_source_url'):
            lines.extend([f'**Modified source:** {c["modified_source_url"]}', ''])
        if c.get('bundled_mpl'):
            bundled = ', '.join(f"{x['name']} {x['version']}" for x in c['bundled_mpl'])
            lines.extend([f'**Bundled MPL components:** {bundled}', ''])
    lines.extend(['<a id="microsoft-runtime-terms"></a>', '### Microsoft Visual C++ Runtime', '',
                  'Microsoft distributable code is subject to separate Microsoft terms.', '',
                  '[Runtime 14.51 terms](https://visualstudio.microsoft.com/wp-content/uploads/2025/10/Visual-C-V14-License-Redistributable_and_Runtime_ENU.docx) | '
                  '[Runtime 14.40 terms](https://visualstudio.microsoft.com/wp-content/uploads/2021/09/Visual-C-Runtime-2015-2022-License-1.docx)', ''])
    if microsoft_terms.strip():
        lines.extend(['**Applicable upstream Microsoft terms:**', '',
                      safe_fence(microsoft_terms) + 'text', microsoft_terms.strip(),
                      safe_fence(microsoft_terms), ''])
    return '\n'.join(lines).rstrip() + '\n'


def extract_microsoft_terms(old):
    """Preserve the legacy full Microsoft notice without publishing provenance JSON."""
    marker = re.search(r'(?ms)^FULMINATE-MICROSOFT-BEGIN\s*\n(.*?)^FULMINATE-MICROSOFT-END\s*$', old)
    if marker:
        all_texts = re.findall(r'(?ms)^FULMINATE-TEXT: [a-f0-9]{64}\s*\n(.*?)^FULMINATE-END-TEXT\s*$', marker.group(1))
        return '\n\n'.join(t.strip() for t in all_texts if t.strip())
    marker = re.search(r'(?ms)^\*\*Applicable upstream Microsoft terms:\*\*\s*\n+(`{3,})text\n(.*?)\n\1\s*$', old)
    return marker.group(2) if marker else ''


def render(components, microsoft_terms=''):
    """Backward-compatible entry point for explicit Markdown regeneration."""
    return markdown_licenses(components, microsoft_terms)


def normalize(name):
    return re.sub(r'[-_.]+', '-', name.lower())


def obligation(license_id):
    declaration = license_id.strip().splitlines()[0] if license_id.strip() else 'Unknown'
    if not re.search(r'(?i)\b(MIT|BSD|Apache|PSF|ISC|OFL|Unicode|Zlib|Unlicense|CC0|MPL|LGPL|A?GPL)(?:\b|[- ])', declaration):
        return 'unresolved-evidence'
    return 'unresolved' if re.search(r'(?i)\b(?:A?GPL|LGPL|MPL)(?:-|\s+\d)', declaration) else 'none'


def parse_notice(text):
    """Read published Markdown, verifying that every referenced legal text exists."""
    if not text.startswith('# Third-Party Licenses\n'):
        raise ValueError('Notice must be the generated single-file Markdown format')
    # Extract all complete fenced legal bodies. The digest is internal only.
    blocks = {}
    pattern = re.compile(
        r'(?ms)^<a id="(?P<id>(?:license|notice)-[0-9]{4})"></a>\n'
        r'### [^\n]+\n\n\*\*Applies to:\*\* (?P<owners>[^\n]+)\n\n'
        r'\*\*Source file\(s\):\*\* (?P<files>[^\n]+)\n\n'
        r'(?P<fence>`{3,})text\n(?P<body>.*?)\n(?P=fence)\s*(?=\n<a id=|\n## |\Z)'
    )
    for match in pattern.finditer(text):
        bid = match.group('id')
        if bid in blocks:
            raise ValueError('Duplicate Markdown legal-text block: ' + bid)
        owner_tokens = re.findall(r'`([^`]+)`', match.group('owners'))
        owners = set()
        for token in owner_tokens:
            try:
                eco, rest = token.split(':', 1)
                name, version = rest.rsplit('@', 1)  # scoped npm names start with @
            except ValueError as error:
                raise ValueError('Invalid owner in Markdown: ' + token) from error
            if eco not in ('runtime', 'python', 'cargo', 'npm', 'native', 'dll') or not name or not version:
                raise ValueError('Invalid owner in Markdown: ' + token)
            owners.add((eco, normalize(name), version))
        files = re.findall(r'`([^`]+)`', match.group('files'))
        if not owners or not files or not match.group('body').strip():
            raise ValueError('Legal text has missing attribution or source: ' + bid)
        blocks[bid] = {'owners': owners,
                       'files': files, 'sha256': digest(match.group('body').encode('utf-8'))}
    # The table is the public component register, not a hidden JSON inventory.
    records = {}
    section = None
    ecosystems = {'Python & Runtime': ('runtime', 'python'),
                  'Rust Libraries': ('cargo',), 'Frontend Libraries': ('npm',),
                  'Native Components': ('native', 'dll')}
    owners_by_name = {}
    for line in text.splitlines():
        if line.startswith('### ') and line[4:] in ecosystems:
            section = line[4:]
            continue
        if line.startswith('## 3.'):
            section = None
        if section is None or not line.startswith('|') or line.startswith('|---') or 'Component | Version |' in line:
            continue
        cells = [x.strip() for x in re.split(r'(?<!\\)\|', line.strip('|'))]
        if len(cells) != 3:
            raise ValueError('Invalid Markdown component table row: ' + line)
        name, version, lic = cells
        name = name.replace(r'\|', '|')
        notice_target = re.search(r'\s+\(\[notices\]\(#(notice-[0-9]{4})\)\)$', name)
        name = re.sub(r'\s+\(\[notices\]\(#notice-[0-9]{4}\)\)$', '', name)
        if section == 'Native Components' and name == 'Microsoft Visual C++ Runtime' and version in ('14.51', '14.40') and lic == '[Microsoft terms](#microsoft-runtime-terms)':
            continue
        link = re.fullmatch(r'\[([^\]]+)\]\(#(license-[0-9]{4})\)', lic)
        if not link:
            raise ValueError('Missing linked upstream licence text: ' + line)
        # Python & Runtime needs a concrete owner assignment; legal blocks provide it.
        candidate = []
        for eco in ecosystems[section]:
            key = (eco, normalize(name), version)
            if key in records:
                raise ValueError('Duplicate component table row: ' + repr(key))
            if any(key in block['owners'] for block in blocks.values()):
                candidate.append(key)
        if len(candidate) != 1:
            raise ValueError('Ambiguous or unbacked component table row: ' + line)
        key = candidate[0]
        if link.group(2) not in blocks or key not in blocks[link.group(2)]['owners']:
            raise ValueError('Licence link has no corresponding upstream evidence: ' + repr(key))
        mentioned_notices = {bid for bid, block in blocks.items() if bid.startswith('notice-') and key in block['owners']}
        if bool(notice_target) != bool(mentioned_notices):
            raise ValueError('Missing or misleading notices link: ' + repr(key))
        if notice_target and notice_target.group(1) not in mentioned_notices:
            raise ValueError('Broken notices link: ' + repr(key))
        refs = [{'sha256': b['sha256'], 'source': source}
                for b in blocks.values() if key in b['owners'] for source in b['files']]
        if not refs:
            raise ValueError('No upstream licence evidence for ' + repr(key))
        records[key] = {'ecosystem': key[0], 'name': name, 'version': version,
                        'license': link.group(1), 'texts': refs,
                        'obligation': obligation(link.group(1))}
        if link.group(1) != 'Unknown' and any(x.startswith('MPL') for x in re.findall(r'\bMPL[^ ,/]*', link.group(1))):
            records[key]['obligation'] = 'MPL-2.0'
    if not records:
        raise ValueError('No valid covered components in Markdown notice')
    for block in blocks.values():
        if not block['owners'].issubset(records):
            raise ValueError('Orphan legal text attribution in Markdown notice')
    # Read source-availability details as displayed, without hash metadata.
    # Headers are unambiguous because the component tuple is included in prose.
    terms = text.split('## 5. Source Availability & Special Terms', 1)
    if len(terms) != 2:
        raise ValueError('Source availability section missing')
    for chunk in re.split(r'(?m)^### ', terms[1])[1:]:
        keymatch = re.search(r'\*\*Component:\*\* `([^`]+)`', chunk)
        if not keymatch:
            continue
        try:
            eco, rest = keymatch.group(1).split(':', 1)
            name, version = rest.rsplit('@', 1)
        except ValueError as error:
            raise ValueError('Malformed special-term component') from error
        key = (eco, normalize(name), version)
        if key not in records:
            raise ValueError('Source terms identify an unknown component: ' + repr(key))
        record = records[key]
        source_match = re.search(r'^\*\*Corresponding source:\*\* (https?://\S+)', chunk, re.M)
        if source_match:
            record['source_url'] = source_match.group(1)
        wheel = re.search(r'^\*\*Source distribution / wheel:\*\* (https?://\S+)', chunk, re.M)
        if wheel:
            record['wheel_url'] = wheel.group(1)
        modurl = re.search(r'^\*\*Modified source:\*\* (https?://\S+)', chunk, re.M)
        if modurl:
            record['modified_source_url'] = modurl.group(1)
        bundled = re.search(r'^\*\*Bundled MPL components:\*\* (.+)$', chunk, re.M)
        if bundled:
            record['bundled_mpl'] = [{'name': x.rsplit(' ', 1)[0], 'version': x.rsplit(' ', 1)[1], 'license': 'MPL-2.0'}
                                     for x in bundled.group(1).split(', ')]
            record['obligation'] = 'MPL-2.0'
    return records



def snapshot(stage):
    return {p.relative_to(stage).as_posix(): digest(p.read_bytes()) for p in sorted(stage.rglob('*')) if p.is_file()}


def validate(root, stage, lock, report, owned=(), python_archive=None, microsoft_report=None,
             pip_wheel=None, *, write_report=True):
    blockers, included = [], []
    records = parse_notice((root / LEGAL[1]).read_text(encoding='utf-8'))
    current = collect(root, stage)
    try:
        pins = {name: pin['version'] for name, pin in selected_inventory(root, lock).items()}
        blockers.extend(notice_coverage(root, records))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        blockers.append('Dependency inventory invalid: ' + str(exc))
        pins = {}
    staged_names = [normalize(c['name']) for c in current if c['ecosystem'] == 'python']
    if len(staged_names) != len(set(staged_names)):
        blockers.append('Duplicate staged Python distribution metadata')
    for c in current:
        key = (c['ecosystem'], normalize(c['name']), c['version'])
        record = records.get(key)
        included.append({'component': key, 'covered': bool(record),
                         'source_evidence': {k: v for k, v in c.items()
                                             if k in ('source_status', 'source_url', 'source_sha256',
                                                      'wheel_url', 'wheel_sha256', 'modified_files',
                                                      'modified_source_url', 'bundled_mpl')}})
        if not record:
            blockers.append('Missing coverage: ' + str(key) + '. Generate and review an updated candidate notice.')
            continue
        if record['license'] != readable_license(c['license']):
            blockers.append('Declared licence changed: ' + str(key))
        mpl_required = is_mpl(c['license']) or bool(c.get('bundled_mpl'))
        # Full source provenance remains independently verified from upstream.
        # Verification status and modified-file evidence stay in the internal report.
        # Public Markdown retains source links and modified-source availability.
        mpl_verified = (mpl_required
                        and (is_mpl(c['license']) or obligation(c['license']) == 'none')
                        and record['license'] == readable_license(c['license'])
                        and record['obligation'] == 'MPL-2.0'
                        and c.get('source_status') == 'verified'
                        and bool(c.get('source_url')) and bool(c.get('source_sha256'))
                        and all(record.get(k) == c.get(k) for k in (
                            'source_url', 'wheel_url',
                            'modified_source_url', 'bundled_mpl')))
        if not mpl_verified and (mpl_required or record['obligation'] != 'none' or obligation(c['license']) != 'none'):
            detail = ' (MPL source evidence missing, inaccessible or changed)' if mpl_required else ''
            blockers.append('Unresolved obligation' + detail + ': ' + str(key))
        refs = {r['sha256'] for r in record['texts']}
        for source, value in c['evidence']:
            if value and digest(value.encode()) not in refs:
                blockers.append('Changed/missing upstream notice: ' + str(key) + ' ' + source)
        if c['ecosystem'] == 'python' and pins.get(normalize(c['name'])) != c['version']:
            blockers.append('Selected lock mismatch: ' + str(key))
    actual_python = {normalize(c['name']) for c in current if c['ecosystem'] == 'python'}
    for name in pins.keys() - actual_python:
        blockers.append('Locked package absent: ' + name)
    manifest = stage / 'module-manifest.json'
    selected_modules = json.loads(manifest.read_text(encoding='utf-8-sig')) if manifest.exists() else None
    if not manifest.exists():
        blockers.append('Selected module manifest is missing')
    profiles_path = root / 'requirements/constraints/profiles.json'
    if profiles_path.exists() and selected_modules:
        modules = {m['id'] for m in selected_modules['modules']}
        profiles = json.loads(profiles_path.read_text())
        if not profile_matches(lock, selected_requirements(root, modules), profiles):
            blockers.append('Selected modules do not match a supported Python lock profile')
        if any(c['ecosystem'] == 'runtime' and c['version'] != profiles['python_version'] for c in current):
            blockers.append('Python runtime version differs from supported profiles')
    owners = {}
    site = stage / 'python/Lib/site-packages'
    for record in site.glob('*.dist-info/RECORD'):
        with record.open(encoding='utf-8', newline='') as stream:
            for rel, hash_value, *_ in csv.reader(stream):
                if hash_value.startswith('sha256='):
                    owners[(site / rel).resolve()] = base64.urlsafe_b64decode(hash_value[7:] + '===').hex()
    provenance = {digest(Path(p).read_bytes()) for p in owned if Path(p).is_file()}
    native_evidence, runtime_data = {}, None
    if (stage / 'python/python.exe').exists() and not python_archive:
        blockers.append('Pinned Python archive evidence is required (--python-archive)')
    if any((site / 'bin').glob('*.exe')) and not pip_wheel:
        blockers.append('Pinned pip launcher evidence is required (--pip-wheel)')
    for label, supplied, loader in (
        ('Python archive', python_archive, lambda: python_archive_evidence(root, python_archive)),
        ('Python launchers', pip_wheel, lambda: launcher_evidence(root, stage, pip_wheel, python_archive)),
    ):
        if supplied:
            try:
                native_evidence.update(loader())
            except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile) as exc:
                blockers.append(label + ' evidence invalid: ' + str(exc))
    microsoft = {}
    if microsoft_report:
        try:
            microsoft, runtime_data = microsoft_evidence(stage, microsoft_report)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            blockers.append('Microsoft evidence invalid: ' + str(exc))
    if any(p.is_file() and re.match(r'(?i)^(msvcp|vcruntime|concrt)', p.name)
           for p in stage.rglob('*')):
        if not extract_microsoft_terms((root / LEGAL[1]).read_text(encoding='utf-8')):
            blockers.append('Staged Microsoft runtime requires applicable licence terms in the public notice')
    for p in stage.rglob('*'):
        if not p.is_file():
            continue
        with p.open('rb') as stream:
            header = stream.read(4)
        if p.suffix.lower() not in NATIVE and not header.startswith((b'MZ', b'\x7fELF')):
            continue
        sha = digest(p.read_bytes())
        rel = p.relative_to(stage).as_posix()
        ms = bool(re.match(r'(?i)(vcruntime|msvcp|concrt)', p.name))
        verified = microsoft.get(rel) == sha if ms else native_evidence.get(rel) == sha
        included.append({'binary': rel, 'sha256': sha,
                         'provenance': 'microsoft-report' if ms and verified else 'verified-native-input' if verified else 'build-output' if sha in provenance and not ms else 'wheel-RECORD' if owners.get(p.resolve()) == sha else 'unresolved'})
        if verified or (sha in provenance and not ms):
            continue
        if re.match(r'(?i)(vcruntime|msvcp|concrt)', p.name):
            blockers.append('Unverified Microsoft redistribution: ' + p.relative_to(stage).as_posix())
        elif (p.parent in (site / 'bin', stage / 'python/Scripts') and p.suffix.lower() == '.exe') or owners.get(p.resolve()) != sha:
            blockers.append('Native provenance/evidence unresolved: ' + p.relative_to(stage).as_posix())
    if stage.resolve() in report.resolve().parents:
        raise ValueError('Internal validation report must be outside the release stage')
    for rel in LEGAL:
        (stage / rel).write_bytes((root / rel).read_bytes())
    result = dict(status='blocked' if blockers else 'validated', included_components=included, selected_modules=selected_modules,
        blockers=blockers, stage=str(stage.resolve()), files=snapshot(stage))
    if runtime_data is not None:
        result['microsoft_runtime_provenance'] = runtime_data
    result['microsoft_packaging_authorization'] = 'project-owner-permitted; entitlement remains unresolved'
    report.parent.mkdir(parents=True, exist_ok=True)
    if write_report:
        report.write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def validate_zip(path, stage, report, root=None):
    result = json.loads(report.read_text(encoding='utf-8'))
    if result['status'] != 'validated' or result['stage'] != str(stage.resolve()) or result['files'] != snapshot(stage):
        raise ValueError('ZIP requires an unchanged, successfully validated stage')
    if root and any(digest((root / name).read_bytes()) != result['files'].get(name) for name in LEGAL):
        raise ValueError('Root legal files changed after stage validation')
    prefix = stage.name + '/'
    actual = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename.replace('\\', '/')
            if info.is_dir() or name.endswith('/'):
                continue
            if not name.startswith(prefix) or '..' in name.split('/'):
                raise ValueError('Unexpected ZIP path: ' + name)
            rel = name[len(prefix):]
            if rel in actual:
                raise ValueError('Duplicate ZIP path: ' + rel)
            if rel.lower().startswith('licenses/') or Path(rel).name.lower() in {
                'third-party-license-validation.json', 'inventory.json', 'legal_release_checklist.md', 'evidence_gaps.md',
                'functiongemma_release_template.md', 'microsoft_redistribution.md', 'upstream_evidence.json',
                'license-validation.ps1'}:
                raise ValueError('Internal legal material in ZIP: ' + rel)
            actual[rel] = digest(archive.read(info))
    if actual != result['files'] or any(name not in actual for name in LEGAL):
        raise ValueError('ZIP differs from validated stage or lacks root legal materials')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', required=True, type=Path)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--validate', type=Path, metavar='LOCK')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--zip', type=Path)
    parser.add_argument('--output', type=Path, help='Write a notice candidate for review without replacing the checked-in notice')
    parser.add_argument('--owned', action='append', default=[])
    for flag in ('python-archive', 'microsoft-report', 'pip-wheel'):
        parser.add_argument('--' + flag, type=Path)
    args = parser.parse_args()
    if args.output and (args.validate or args.zip):
        parser.error('--output is only for explicit notice generation')
    if args.zip:
        validate_zip(args.zip, args.stage, args.report, args.root)
    elif args.validate:
        result = validate(args.root, args.stage, args.validate, args.report, args.owned,
                          args.python_archive, args.microsoft_report, args.pip_wheel)
        if result['blockers']:
            raise SystemExit(f"Release blocked: {len(result['blockers'])} findings; see {args.report}")
    else:
        old_text = ''
        for candidate in (args.root / 'THIRD_PARTY_LICENSES.md',):
            if candidate.is_file():
                old_text = candidate.read_text(encoding='utf-8')
                if extract_microsoft_terms(old_text):
                    break
        components = collect(args.root, args.stage, fetch=True)
        verify_generation_inventory(args.root, components)
        content = render(components, extract_microsoft_terms(old_text))
        parse_notice(content)  # Validate new notice before replacing checked-in file.
        target = args.output or args.root / LEGAL[1]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8', newline='\n')
        print(f'Generated {target} with {content.count(chr(10)):,} lines')

if __name__ == '__main__':
    main()
