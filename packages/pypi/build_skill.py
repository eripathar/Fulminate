"""Build a lightweight skill or a complete native-platform offline plugin."""
import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from . import build_package
else:
    import build_package

REPO = build_package.REPO
SKILL = REPO / "plugins/fulminate-reco/skills/fulminate-reco"
SKILL_FILES = {"SKILL.md", "run.py", "agents/openai.yaml", "examples/sample.xlsx", "examples/sample.json"}
PLUGIN_MANIFEST = ".claude-plugin/plugin.json"
PLUGIN_SKILL = "skills/fulminate-reco"
PYTHON_VERSIONS = ("3.12", "3.13")
PLATFORMS = ("windows", "ubuntu")
MAX_FILES = 199
SKILL_RESOURCES = {"run.py", "examples/sample.xlsx", "examples/sample.json", "LICENSE"}
MAX_BYTES = 200_000_000


def archive_name(version, target=None):
    """Plugins use the SemVer release spelling; the skill ZIP uses the pre-alpha label."""
    if target:
        return f"fulminate-reco-plugin-{target}-{plugin_version(version)}.zip"
    return f"fulminate-reco-skills-{version}-prealpha.zip"


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def native_target():
    target = "windows" if sys.platform == "win32" else "ubuntu" if sys.platform == "linux" else None
    if not target or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("Build offline plugins on native Windows or Linux x64.")
    return target


def plugin_version(version):
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:(a|b|rc)(\d+))?", version)
    if not match:
        raise ValueError(f"Unsupported plugin release version: {version}")
    release, stage, number = match.groups()
    if not stage:
        return release
    label = {"a": "alpha", "b": "beta", "rc": "rc"}[stage]
    return f"{release}-{label}.{number}"


def plugin_manifest(data, version):
    manifest = json.loads(data)
    if (not isinstance(manifest, dict) or manifest.get("name") != "fulminate-reco"
            or manifest.get("version") != plugin_version(version) or "skills" in manifest):
        raise ValueError("The plugin manifest must use the default skills folder and match the wheel version.")


def wheel_metadata(wheel):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        metadata_files = [name for name in names if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(metadata_files) != 1 or len(set(names)) != len(names):
            raise ValueError(f"Invalid wheel metadata: {wheel.name}")
        headers = BytesParser().parsebytes(archive.read(metadata_files[0]), headersonly=True)
        return headers, names


def wheel_version(wheel):
    headers, names = wheel_metadata(wheel)
    version = headers["Version"]
    if (headers["Name"] != "fulminate" or wheel.name != f"fulminate-{version}-py3-none-any.whl"
            or not build_package.ENTRY_FILES.issubset(names)):
        raise ValueError("Expected the existing universal Fulminate release wheel.")
    config = tomllib.loads((build_package.PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    if version != config["project"]["version"]:
        raise ValueError("The wheel and current release versions differ.")
    return version


def source_files(version):
    files = {name: (SKILL / name).read_bytes() for name in SKILL_FILES}
    if f'engine-requirement: "fulminate=={version}"' not in files["SKILL.md"].decode("utf-8"):
        raise ValueError("The skill and engine versions differ.")
    files["LICENSE"] = (REPO / "LICENSE").read_bytes()
    return files


def download_wheels(wheel, wheelhouse):
    """Resolve on the actual target OS/Python, including environment markers."""
    wheel_version(wheel)
    native_target()
    py = f"{sys.version_info.major}.{sys.version_info.minor}"
    if py not in PYTHON_VERSIONS:
        raise ValueError("Resolve wheels using Python 3.12 or 3.13.")
    destination = wheelhouse / py
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"Use a new wheelhouse directory for Python {py}.")
    destination.mkdir(parents=True, exist_ok=True)
    config = tomllib.loads((build_package.PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    helper = config["tool"]["fulminate-skill"]["helper-requirement"]
    subprocess.run([sys.executable, "-m", "pip", "download", "--disable-pip-version-check", "--only-binary=:all:",
                    "--dest", str(destination), str(wheel), helper], check=True)
    # Record the actual native build target; reject accidental mixed-platform wheelhouses.
    (destination / "target.json").write_text(json.dumps({"platform": native_target(), "python": py}), encoding="utf-8")
    if digest_file(destination / wheel.name) != digest_file(wheel):
        raise ValueError("Resolved wheel differs from the existing Fulminate release wheel.")


def wheelhouse_files(wheel, wheelhouse, target):
    files, groups, hashes = {}, {}, {}
    for py in PYTHON_VERSIONS:
        directory = wheelhouse / py
        if json.loads((directory / "target.json").read_text(encoding="utf-8")) != {"platform": target, "python": py}:
            raise ValueError(f"Wrong wheelhouse target for Python {py}.")
        group = sorted(directory.glob("*.whl"))
        if ({p.name for p in directory.iterdir()} != {"target.json", *(p.name for p in group)}
                or not any(p.name == wheel.name for p in group)):
            raise ValueError(f"Incomplete wheelhouse for Python {py}.")
        groups[py] = [p.name for p in group]
        for path in group:
            if not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", path.name):
                raise ValueError(f"Invalid wheel filename: {path.name}")
            name = f"wheels/{path.name}"
            digest = digest_file(path)
            if (path.name == wheel.name and digest != digest_file(wheel)) or (name in hashes and hashes[name] != digest):
                raise ValueError(f"Different bytes for the same wheel filename: {path.name}")
            hashes[name], files[name] = digest, path
    return files, groups, hashes


def notices(wheels):
    lines = ["# Bundled third-party notices", "", "All wheels are redistributed unmodified. Their original licence texts, metadata and notices are retained inside the wheel files.", ""]
    for path in sorted(wheels.values()):
        headers, names = wheel_metadata(path)
        legal = [name for name in names if any(word in PurePosixPath(name).name.lower() for word in ("license", "licence", "copying", "notice")) and not name.endswith(".py")]
        lines += [f"## {path.name}", "", f"Licence: {headers.get('License-Expression') or headers.get('License') or 'See wheel metadata'}", "", *[f"- `{name}`" for name in legal], ""]
    return "\n".join(lines).encode("utf-8")


def expected_source(version, target):
    prefix = (PLUGIN_SKILL if target else "fulminate-reco") + "/"
    files = {prefix + name: data for name, data in source_files(version).items()}
    if target:
        # Offline plugins carry only the Reco skill; the app skill ships with the Windows app.
        data = build_package.plugin_manifest_bytes()
        plugin_manifest(data, version)
        files[PLUGIN_MANIFEST] = data
    return prefix, files


def validate_archive(path, wheel):
    version = wheel_version(wheel)
    target = next((t for t in PLATFORMS if path.name == archive_name(version, t)), None)
    if not target and path.name != archive_name(version):
        raise ValueError("Archive name and engine version differ.")
    prefix, source = expected_source(version, target)
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) > MAX_FILES or path.stat().st_size > MAX_BYTES or sum(i.file_size for i in archive.infolist()) > MAX_BYTES:
            raise ValueError("The ZIP exceeds the 199-file or 200 MB bundle limit.")
        if len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Duplicate members or corrupt archive contents.")
        for name in names:
            relative = PurePosixPath(name)
            if (relative.is_absolute() or ".." in relative.parts or relative.as_posix() != name
                    or not re.fullmatch(r"[A-Za-z0-9_ ./(),+-]+", name)
                    or any(part.rstrip(" .") != part or len(part) > 255 for part in relative.parts)
                    or len(name) > 472 or len(relative.parts) > 12):
                raise ValueError(f"Unsupported archive member: {name}")
        for name, data in source.items():
            if archive.read(name) != data:
                raise ValueError(f"Skill or manifest differs from canonical source: {name}")
        expected = set(source)
        manifest = json.loads(archive.read(prefix + "runtime.json"))
        if manifest["version"] != version:
            raise ValueError("The runtime manifest and wheel versions differ.")
        if not target:
            # The online skill bundles only the Fulminate wheel.
            resources = {f"wheels/{wheel.name}", *SKILL_RESOURCES}
        else:
            if manifest["platform"] != target or set(manifest["python_wheels"]) != set(PYTHON_VERSIONS):
                raise ValueError("Offline manifest platform or Python support differs.")
            groups = manifest["python_wheels"]
            if any(wheel.name not in group or len(group) != len(set(group)) for group in groups.values()):
                raise ValueError("Invalid per-Python wheel selection.")
            wheels = {f"wheels/{n}" for group in groups.values() for n in group}
            if not all(re.fullmatch(r"wheels/[A-Za-z0-9_.+-]+\.whl", n) for n in wheels):
                raise ValueError("Unexpected wheelhouse path.")
            resources = wheels | SKILL_RESOURCES | {"THIRD_PARTY_NOTICES.md"}
        build_package._verify_members(list(manifest["files"]), resources, "runtime manifest")
        for name, digest in manifest["files"].items():
            with archive.open(prefix + name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Source integrity check failed: {name}")
        if manifest["files"][f"wheels/{wheel.name}"] != digest_file(wheel):
            raise ValueError("Bundled engine differs from the existing Fulminate wheel.")
        expected.update(prefix + name for name in resources | {"runtime.json"})
        build_package._verify_members(names, expected, path.name)
        report = {"version": version, "files": len(names), "skill_count": sum(n.endswith("/SKILL.md") for n in names),
                  "skill_path": prefix.rstrip("/"), "bytes": path.stat().st_size}
        if target:
            report.update(plugin_version=plugin_version(version), platform=target)
        return report


def build(outdir, wheel, *, plugin=False, wheelhouse=None):
    version = wheel_version(wheel)
    target = native_target() if plugin else None
    prefix, files = expected_source(version, target)
    if plugin:
        if wheelhouse is None:
            raise ValueError("Resolve all three native Python wheel sets with --download-wheels first.")
        wheels, groups, hashes = wheelhouse_files(wheel, wheelhouse, target)
        legal = notices(wheels)
        files[prefix + "THIRD_PARTY_NOTICES.md"] = legal
        resources = {name: hashlib.sha256(files[prefix + name]).hexdigest()
                     for name in ("run.py", "examples/sample.xlsx", "examples/sample.json", "LICENSE", "THIRD_PARTY_NOTICES.md")}
        manifest = {"version": version, "platform": target, "python_wheels": groups, "files": resources | hashes}
        files[prefix + "runtime.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        files.update({prefix + name: path for name, path in wheels.items()})
    else:
        resources = {name: hashlib.sha256(files[prefix + name]).hexdigest() for name in SKILL_RESOURCES}
        resources[f"wheels/{wheel.name}"] = digest_file(wheel)
        files[prefix + "runtime.json"] = (json.dumps({"version": version, "files": resources}, indent=2,
                                                     sort_keys=True) + "\n").encode("utf-8")
        files[prefix + f"wheels/{wheel.name}"] = wheel
    name = archive_name(version, target)
    outdir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="fulminate-skill-build-", dir=outdir) as temporary:
        artifact = Path(temporary) / name
        with ZipFile(artifact, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for member, value in sorted(files.items()):
                entry = ZipInfo(member, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                if isinstance(value, Path):
                    # Wheels are already ZIP archives: avoid expanding or recompressing them.
                    entry.compress_type = 0
                    with value.open("rb") as source, archive.open(entry, "w") as dest:
                        shutil.copyfileobj(source, dest)
                else:
                    archive.writestr(entry, value)
        validate_archive(artifact, wheel)
        destination = outdir / name
        artifact.replace(destination)
        return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=build_package.PACKAGE / "dist")
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--plugin", action="store_true")
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--download-wheels", action="store_true")
    args = parser.parse_args()
    try:
        if args.download_wheels:
            if not args.wheelhouse:
                parser.error("--wheelhouse is required for --download-wheels.")
            download_wheels(args.wheel.resolve(), args.wheelhouse.resolve())
        else:
            artifact = args.validate or build(args.outdir.resolve(), args.wheel.resolve(), plugin=args.plugin,
                                              wheelhouse=args.wheelhouse)
            print(json.dumps({"archive": str(artifact), **validate_archive(artifact, args.wheel)}))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Skill build failed: {exc}\n")
