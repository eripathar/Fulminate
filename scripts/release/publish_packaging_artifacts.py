"""Collect verified Fulminate ZIPs in a draft and publish the completed release."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen
from zipfile import ZipFile, BadZipFile


REPOSITORY = 'eripathar/Fulminate'
PACKAGING_WORKFLOWS = {
    'full': {'packaging.yml': 'Both', 'packaging-desktop.yml': 'Desktop', 'packaging-webserver.yml': 'WebServer'},
    'setup': {
        'packaging-setup-lite-portable.yml': 'Both',
        'packaging-setup-lite-portable-desktop.yml': 'Desktop',
        'packaging-setup-lite-portable-webserver.yml': 'WebServer',
    },
    'reco-desktop': {'packaging-reco-setup.yml': 'Desktop'},
    'reco-plugin': {'publish-fulminate.yml': 'Both'},
}
RECO_PLUGIN_TARGETS = ('windows', 'ubuntu', 'legacy')
NOTES_MARKER = '<!-- Insert verified, user-facing release highlights here. -->'


def reco_zip_names(version, semver):
    """Versioned AI ZIPs uploaded directly by publish-fulminate.yml: plugins first, then skills."""
    return ([f'fulminate-reco-plugin-{target}-{semver}.zip' for target in RECO_PLUGIN_TARGETS]
            + [f'fulminate-reco-skills-{version}-prealpha.zip', f'fulminate-reco-skill-legacy-{version}-prealpha.zip'])


def release_version(tag):
    match = re.fullmatch(r'v?(\d+\.\d+\.\d+)(?:a(\d+)(?:-prealpha)?|-alpha\.(\d+))', tag, re.ASCII)
    if not match:
        raise ValueError('Enter a Fulminate alpha release tag, such as v0.63.0a0-prealpha.')
    base, python_alpha, semver_alpha = match.groups()
    alpha = python_alpha or semver_alpha
    return f'{base}a{alpha}', f'{base}-alpha.{alpha}'


def desktop_zip_names(kind, variant, version):
    package_tag = f'v{version}-prealpha'
    if kind == 'reco-desktop':
        return [f'fulminate-reco-setup-win-x64-{package_tag}.zip']
    flavor = 'full' if kind == 'full' else 'setup-lite-portable'
    variants = ('desktop', 'webserver') if variant == 'Both' else (variant.lower(),)
    return [f'fulminate-{name}-{flavor}-win-x64-{package_tag}.zip' for name in variants]


def select(kind, run, artifacts, tag, default_branch):
    version, semver = release_version(tag)
    workflow = run['path'].split('@', 1)[0].removeprefix('.github/workflows/')
    variant = PACKAGING_WORKFLOWS.get(kind, {}).get(workflow)
    if (not variant or run['event'] != 'workflow_dispatch' or run['conclusion'] != 'success'
            or run['head_branch'] != default_branch or (run.get('head_repository') or {}).get('full_name') != REPOSITORY
            or not re.fullmatch(r'[a-f0-9]{40}', run['head_sha'])):
        raise ValueError('Expected a successful manual run of the selected packaging workflow on the default branch.')

    direct = False
    if kind == 'reco-plugin':
        if any(artifact['name'].startswith('fulminate-reco-plugin-windows-') for artifact in artifacts):
            # Names carry the version, so a run built for another version cannot match this tag.
            artifact_names = zip_names = reco_zip_names(version, semver)
            direct = True  # upload-artifact v7 archive:false: digest covers the actual release ZIP.
        else:
            verified_name = 'fulminate-reco-plugin-verified'
            if not any(artifact['name'] == verified_name for artifact in artifacts):
                verified_name += '-windows-latest'  # Preserve the previous verified release layout.
            artifact_names = [verified_name]
            zip_names = [f'fulminate-reco-plugin-{semver}.zip', f'fulminate-reco-skill-{version}-prealpha.zip']
    elif kind == 'reco-desktop':
        artifact_names = ['fulminate-reco-setup']
        zip_names = desktop_zip_names(kind, variant, version)
    else:
        zip_names = desktop_zip_names(kind, variant, version)
        full_artifact = 'public-packages' if variant == 'Both' else f'public-packages-{variant}'
        artifact_names = [full_artifact] if kind == 'full' else zip_names

    selected = []
    for name in artifact_names:
        matches = [record for record in artifacts if record['name'] == name]
        if len(matches) != 1 or matches[0]['expired']:
            raise ValueError(f'Missing, expired or ambiguous artifact: {name}')
        artifact = matches[0]
        if (not re.fullmatch(r'sha256:[a-f0-9]{64}', artifact.get('digest') or '')
                or type(artifact['id']) is not int or not 0 < artifact['id'] < 2**53):
            raise ValueError(f'Invalid artifact metadata: {name}')
        selected.append(artifact)
    return {
        'ids': [artifact['id'] for artifact in selected],
        'zips': zip_names,
        'setup_digests': {a['name']: a['digest'][7:] for a in selected} if kind == 'setup' else {},
        'direct_digests': {a['name']: a['digest'][7:] for a in selected} if direct else {},
        'engine_version': version,
        'plugin_version': semver,
        'sha': run['head_sha'],
    }


def verified_assets(plan, directory):
    zips = plan['zips']
    setup_digests = plan['setup_digests']
    direct_digests = plan.get('direct_digests', {})
    names = set(zips)
    if not setup_digests and not direct_digests:
        names.update(name + '.sha256' for name in zips)
    files = list(directory.iterdir())
    if {path.name for path in files} != names or any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError('Downloaded files do not match the selected package type and release version.')

    assets = []
    for name in zips:
        archive = directory / name
        checksum = directory / (name + '.sha256')
        with archive.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        expected_record = f'{digest}  {name}'
        if direct_digests:
            if digest != direct_digests[name]:
                raise ValueError(f'Checksum mismatch: {name}')
            # Verify the embedded versions too, not only the ZIP names.
            try:
                with ZipFile(archive) as bundle:
                    target = next((t for t in RECO_PLUGIN_TARGETS
                                   if name == f'fulminate-reco-plugin-{t}-{plan["plugin_version"]}.zip'), None)
                    prefix = 'skills/fulminate-reco/' if target else 'fulminate-reco/'
                    skill = bundle.read(prefix + 'SKILL.md').decode('utf-8')
                    versions = re.findall(r'^  engine-requirement: "fulminate==([^"\s]+)"$', skill, re.M)
                    manifest = json.loads(bundle.read(prefix + 'runtime.json'))
                    if versions != [plan['engine_version']] or manifest['version'] != plan['engine_version']:
                        raise ValueError(f'Release tag and skill version differ: {name}')
                    if target:
                        plugin = json.loads(bundle.read('.claude-plugin/plugin.json'))
                        # The legacy plugin is platform-independent and has no platform field.
                        if manifest.get('platform', 'legacy') != target or plugin['version'] != plan['plugin_version']:
                            raise ValueError(f'Release tag or target differs: {name}')
            except (BadZipFile, KeyError, UnicodeError) as exc:
                raise ValueError(f'Invalid release ZIP: {name}') from exc
            # Like Setup, write the release checksum from the verified Actions digest.
            checksum.write_text(expected_record + '\n', encoding='ascii')
        elif setup_digests:
            if digest != setup_digests[name]:
                raise ValueError(f'Checksum mismatch: {name}')
            checksum.write_text(expected_record + '\n', encoding='ascii')
        elif checksum.stat().st_size > 512 or checksum.read_text(encoding='ascii').rstrip('\r\n') != expected_record:
            raise ValueError(f'Checksum mismatch: {name}')
        assets.extend((archive, checksum))
    return assets


def find_release(tag, releases):
    matching = [release for release in releases if release['tag_name'] == tag]
    if len(matching) > 1:
        raise ValueError('More than one release uses this tag. Resolve the duplicate releases first.')
    return matching[0] if matching else None


def packaging_commit_marker(commit):
    return f'<!-- Fulminate release source: {commit} -->'


def release_command(tag, releases, assets, run_id, commit):
    release = find_release(tag, releases)
    if release:
        if release.get('immutable'):
            raise ValueError('The published release is immutable. Add assets to a draft before publishing.')
        if not release['draft']:
            raise ValueError('Add assets to a draft before publishing.')
        if packaging_commit_marker(commit) not in (release.get('body') or ''):
            raise ValueError('The draft must belong to the same verified packaging commit.')
        existing = {asset['name'].casefold() for asset in release['assets']}
        for asset in assets:
            if asset.name.casefold() in existing:
                raise ValueError(f'Release asset already exists: {asset.name}')
        command = ['release', 'upload', tag]
    else:
        notes = f'Packages from [Actions run {run_id}](https://github.com/{REPOSITORY}/actions/runs/{run_id}).'
        command = ['release', 'create', tag, '--verify-tag', '--draft', '--prerelease', '--latest=false', '--title', tag,
                   '--notes', f'{notes}\n\n{packaging_commit_marker(commit)}']
    return [*command, '--repo', REPOSITORY, *(str(asset) for asset in assets)]


def api(endpoint, *, paginate=False):
    command = ['gh', 'api', f'repos/{REPOSITORY}/{endpoint}']
    if paginate:
        command += ['--paginate', '--slurp']
    return json.loads(subprocess.check_output(command, encoding='utf-8'))


def check_tag(tag, sha):
    if api(f'commits/refs/tags/{tag}')['sha'] != sha:
        raise ValueError('The release tag must point to the source commit of the selected packaging run.')


def download_names(tag):
    version, semver = release_version(tag)
    desktop_full, server_full = desktop_zip_names('full', 'Both', version)
    desktop_lite, server_lite = desktop_zip_names('setup', 'Both', version)
    reco_setup, = desktop_zip_names('reco-desktop', 'Desktop', version)
    windows, ubuntu, legacy_plugin, skill, legacy_skill = reco_zip_names(version, semver)
    return {
        'DESKTOP_FULL_URL': desktop_full, 'DESKTOP_LITE_URL': desktop_lite,
        'SERVER_FULL_URL': server_full, 'SERVER_LITE_URL': server_lite, 'RECO_SETUP_URL': reco_setup,
        'SKILL_ZIP_URL': skill, 'OFFLINE_WINDOWS_URL': windows, 'OFFLINE_UBUNTU_URL': ubuntu,
        'LEGACY_SKILL_URL': legacy_skill, 'LEGACY_PLUGIN_URL': legacy_plugin,
    }


def render_notes(template, tag, assets, highlights, previous_tag=None):
    downloads = download_names(tag)
    if not highlights.strip():
        raise ValueError('Enter verified release highlights before publishing.')
    legacy = {downloads[key] + suffix for key in ('LEGACY_SKILL_URL', 'LEGACY_PLUGIN_URL') for suffix in ('', '.sha256')}
    if not legacy.intersection(asset['name'] for asset in assets):
        template, removed = re.subn(r'<details>\n<summary>Legacy downloads</summary>\n.*?</details>\n\n',
                                    '', template, flags=re.S)
        if removed != 1:
            raise ValueError('The template is missing its optional legacy download section.')
        del downloads['LEGACY_SKILL_URL'], downloads['LEGACY_PLUGIN_URL']

    values = {}
    root = f'https://github.com/{REPOSITORY}'
    encoded_tag = quote(tag, safe='')
    for key, name in downloads.items():
        for expected in (name, name + '.sha256'):
            matches = [asset for asset in assets if asset['name'] == expected]
            if len(matches) != 1 or matches[0].get('state') != 'uploaded' or matches[0].get('size', 0) <= 0:
                raise ValueError(f'Missing, empty or incomplete release asset: {expected}')
        values[key] = f'{root}/releases/download/{encoded_tag}/{quote(name, safe="")}'
    values['CHANGELOG_URL'] = (f'{root}/compare/{quote(previous_tag, safe="")}...{encoded_tag}'
                               if previous_tag else f'{root}/commits/{encoded_tag}/')

    placeholders = re.findall(r'\]\(([A-Z][A-Z0-9_]*_URL)\)', template)
    if sorted(placeholders) != sorted(values) or template.count(NOTES_MARKER) != 1:
        raise ValueError('The release template has an unexpected set of placeholders.')
    body = re.sub(r'\]\(([A-Z][A-Z0-9_]*_URL)\)', lambda m: f']({values[m[1]]})', template)
    if re.search(r'\b[A-Z][A-Z0-9_]*_URL\b', body):
        raise ValueError('The release description still contains placeholders.')
    return body.replace(NOTES_MARKER, highlights.strip())


def previous_release_tag(tag, releases):
    candidates = [release for release in releases
                  if release['tag_name'] != tag and not release['draft'] and release.get('published_at')]
    if not candidates:
        return None
    tags = {entry['name'] for page in api('tags?per_page=100', paginate=True) for entry in page}
    for release in sorted(candidates, key=lambda item: item['published_at'], reverse=True):
        previous = release['tag_name']
        if previous not in tags:
            continue
        result = api(f'compare/{quote(previous, safe="")}...{quote(tag, safe="")}?per_page=1')
        if result['status'] == 'ahead':
            return previous
    return None


def tagged_text(commit, path):
    record = api(f'contents/{path}?ref={commit}')
    if record.get('encoding') != 'base64':
        raise ValueError(f'Cannot read the tagged release file: {path}')
    return base64.b64decode(record['content']).decode('utf-8').replace('\r\n', '\n')


def verify_install_routes(commit, version, semver):
    project = tomllib.loads(tagged_text(commit, 'packages/pypi/pyproject.toml'))['project']
    marketplace = json.loads(tagged_text(commit, '.claude-plugin/marketplace.json'))
    plugins = [plugin for plugin in marketplace['plugins'] if plugin['name'] == 'fulminate-reco']
    if (project['name'] != 'fulminate' or project['version'] != version
            or marketplace['name'] != 'fulminate' or len(plugins) != 1
            or plugins[0]['version'] != semver or plugins[0]['source'] != './plugins/fulminate-reco'):
        raise ValueError('The tagged Python package and Reco marketplace must match the release version.')
    skill = tagged_text(commit, 'plugins/fulminate-reco/skills/fulminate-reco/SKILL.md')
    if not re.search(r'^name: fulminate-reco$', skill, re.M) or f'engine-requirement: "fulminate=={version}"' not in skill:
        raise ValueError('The tagged Reco skill must match the release version.')

    try:
        with urlopen(f'https://pypi.org/pypi/fulminate/{version}/json', timeout=15) as response:
            published = json.load(response)
    except HTTPError as error:
        if error.code != 404:
            raise
        raise ValueError(f'Publish fulminate {version} to PyPI before finalizing this release.') from None
    if (published['info']['name'].lower() != 'fulminate' or published['info']['version'] != version
            or not any(file['packagetype'] == 'bdist_wheel' and not file['yanked'] for file in published['urls'])):
        raise ValueError(f'PyPI does not offer the expected fulminate {version} wheel.')


def list_releases():
    return [release for page in api('releases?per_page=100', paginate=True) for release in page]


def finalize(tag, highlights):
    version, semver = release_version(tag)
    releases = list_releases()
    release = find_release(tag, releases)
    if not release or not release['draft'] or release.get('immutable'):
        raise ValueError('Select an existing draft release to finalize.')
    commit = api(f'commits/refs/tags/{tag}')['sha']
    if packaging_commit_marker(commit) not in (release.get('body') or ''):
        raise ValueError('The draft must belong to the tagged packaging commit.')
    assets = [asset for page in api(f'releases/{release["id"]}/assets?per_page=100', paginate=True) for asset in page]
    template = tagged_text(commit, '.github/release-template.md')
    previous = previous_release_tag(tag, releases)
    body = render_notes(template, tag, assets, highlights, previous)
    verify_install_routes(commit, version, semver)
    check_tag(tag, commit)
    subprocess.run(['gh', 'release', 'edit', tag, '--repo', REPOSITORY, '--verify-tag', '--notes-file', '-',
                    '--draft=false', '--prerelease', '--latest=false'], input=body, encoding='utf-8', check=True)


def main():
    if (os.environ['GITHUB_REPOSITORY'] != REPOSITORY
            or os.environ['CONFIRMED_PUBLIC_REPOSITORY'] != REPOSITORY):
        raise ValueError('Set FULMINATE_PUBLIC_REPOSITORY to the confirmed release repository.')
    tag = os.environ['RELEASE_TAG']
    release_version(tag)
    if sys.argv[1:] == ['finalize']:
        finalize(tag, os.environ.get('RELEASE_HIGHLIGHTS', ''))
        return
    run_id = os.environ['PACKAGING_RUN_ID']
    if not re.fullmatch(r'[1-9][0-9]{0,15}', run_id):
        raise ValueError('Enter the numeric ID of the successful packaging run.')
    run_root = Path(os.environ['RUNNER_TEMP'])
    plan_path = run_root / 'release-plan.json'
    if sys.argv[1:] == ['select']:
        kind = os.environ.get('PACKAGE_KIND', '')
        if kind not in PACKAGING_WORKFLOWS:
            raise ValueError('Choose a package type for attach.')
        run = api(f'actions/runs/{run_id}')
        pages = api(f'actions/runs/{run_id}/artifacts?per_page=100', paginate=True)
        branch = os.environ['DEFAULT_BRANCH']
        plan = select(kind, run, [a for page in pages for a in page['artifacts']], tag, branch)
        if api(f'compare/{plan["sha"]}...{quote(branch, safe="")}?per_page=1')['status'] not in {'identical', 'ahead'}:
            raise ValueError('The packaging commit must be in the default branch history.')
        check_tag(tag, plan['sha'])
        plan_path.write_text(json.dumps(plan), encoding='utf-8')
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
            print('artifact_ids=' + ','.join(map(str, plan['ids'])), file=output)
            raw_zip = bool(plan['setup_digests'] or plan['direct_digests'])
            print(f'skip_decompress={str(raw_zip).lower()}', file=output)
    elif sys.argv[1:] == ['publish']:
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        assets = verified_assets(plan, run_root / 'release-artifacts')
        command = release_command(tag, list_releases(), assets, run_id, plan['sha'])
        check_tag(tag, plan['sha'])
        subprocess.run(['gh', *command], check=True)
    else:
        raise ValueError('Expected select, publish or finalize.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
