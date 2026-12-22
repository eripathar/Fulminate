"""Build and verify the standalone distributions from selected repo files."""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile


PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[1]
PACKAGE_FILES = {"README.md", "pyproject.toml"}
ENTRY_FILES = {"fulminate/__init__.py", "fulminate/__main__.py"}
SKILL_RESOURCE = "fulminate/RECO_SKILL.md"
LOCAL_IMPORT = re.compile(rb"(?<![\w.])(?P<root>Application|cli)(?=\.[A-Za-z_]| import\b)")
APP_LOGGER = re.compile(rb'(logger\.(?:enable|disable)\(")Application(")')


MARKETPLACE = ".claude-plugin/marketplace.json"


def plugin_manifest_bytes(name="fulminate-reco"):
    """The marketplace entry is the only plugin metadata; ZIPs get a plugin.json derived from it."""
    marketplace = json.loads((REPO / MARKETPLACE).read_text(encoding="utf-8"))
    entries = [entry for entry in marketplace.get("plugins", []) if entry.get("name") == name]
    if len(entries) != 1:
        raise ValueError(f"{MARKETPLACE} must list the {name} plugin once.")
    entry = entries[0]
    manifest = {key: entry[key] for key in ("name", "version", "description")}
    return (json.dumps(manifest, indent=2) + "\n").encode("utf-8")


def _stage_skill(staging):
    source = (REPO / "plugins/fulminate-reco/skills/fulminate-reco/SKILL.md").read_text(encoding="utf-8")
    (staging / SKILL_RESOURCE).write_text(source, encoding="utf-8", newline="\n")


def _verify_members(members, expected, filename):
    missing = sorted(expected - set(members))
    unexpected = sorted(set(members) - expected)
    if missing or unexpected or len(members) != len(expected):
        raise ValueError(f"Unexpected archive contents in {filename}. Missing: {missing}. Extra: {unexpected}.")


def _verify_payload(members, required, filename, metadata_dir, *, optional=()):
    names = set(members)
    allowed = required | set(optional)
    for name in names - allowed:
        metadata_name = name.removeprefix(f"{metadata_dir}/")
        if (
            metadata_name != name
            and metadata_name
            and metadata_name == metadata_name.rstrip(" .")
            and not any(char in metadata_name for char in "/\\:")
            and not metadata_name.lower().endswith((".py", ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe"))
        ):
            allowed.add(name)
    _verify_members(members, required | (names & allowed), filename)


def _verify_archive(path, stem, modules):
    if path.suffix == ".whl":
        metadata_dir = f"{stem}.dist-info"
        required_info = {f"{metadata_dir}/{name}" for name in ("METADATA", "WHEEL", "entry_points.txt", "RECORD")}
        with ZipFile(path) as archive:
            members = archive.namelist()
            licenses = (f"{metadata_dir}/licenses/LICENSE", f"{metadata_dir}/LICENSE")
            license_file = next((name for name in licenses if name in members), None)
            if license_file is None:
                raise ValueError(f"Missing LICENSE in {path.name}.")
            _verify_payload(members, modules | {SKILL_RESOURCE, license_file} | required_info, path.name, metadata_dir)
        return

    metadata_dir = f"{stem}/fulminate.egg-info"
    expected = modules | PACKAGE_FILES | {SKILL_RESOURCE, "LICENSE", "PKG-INFO"}
    expected_files = {f"{stem}/{name}" for name in expected}
    expected_dirs = {
        parent.as_posix()
        for name in expected_files
        for parent in PurePosixPath(name).parents
        if parent != PurePosixPath(".")
    }
    with tarfile.open(path, "r:gz") as archive:
        members = []
        for entry in archive:
            if entry.isdir() and (entry.name in expected_dirs or entry.name == metadata_dir):
                continue
            if not entry.isfile():
                raise ValueError(f"Unexpected archive member type in {path.name}: {entry.name}")
            members.append(entry.name)
        _verify_payload(members, expected_files, path.name, metadata_dir, optional=(f"{stem}/setup.cfg",))


def stage_source(staging):
    """Stage the canonical inventory for the Python distribution build."""
    with (PACKAGE / "pyproject.toml").open("rb") as stream:
        config = tomllib.load(stream)
    inventory = tomllib.loads((REPO / "packages/reco-sources.toml").read_text(encoding="utf-8"))
    module_names = inventory["py-modules"]
    if len(set(module_names)) != len(module_names):
        raise ValueError("Duplicate entry in the standalone module list.")
    if not all(name.startswith(("fulminate.Application.", "fulminate.cli.")) for name in module_names):
        raise ValueError("Standalone modules must be under the fulminate namespace.")
    modules = {name.replace(".", "/") + ".py" for name in module_names}
    for root, names in ((REPO, modules | {"LICENSE"}), (PACKAGE, PACKAGE_FILES | ENTRY_FILES)):
        for name in sorted(names):
            source_name = name.removeprefix("fulminate/") if name in modules else name
            source = root / source_name
            if not source.is_file() or not source.resolve().is_relative_to(root):
                raise ValueError(f"Missing or invalid package input: {source_name}")
            destination = staging / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if name.endswith(".py"):
                # Translate the checkout's imports only in the staged PyPI copy.
                data = LOCAL_IMPORT.sub(rb"fulminate.\g<root>", source.read_bytes())
                destination.write_bytes(APP_LOGGER.sub(rb"\g<1>fulminate.Application\2", data))
            else:
                shutil.copyfile(source, destination)
    pyproject = staging / "pyproject.toml"
    config_text = pyproject.read_text(encoding="utf-8")
    heading = "[tool.setuptools]\n"
    if config_text.count(heading) != 1:
        raise ValueError("Missing or duplicate setuptools section.")
    pyproject.write_text(config_text.replace(heading, heading + f"py-modules = {json.dumps(module_names)}\n"),
                         encoding="utf-8", newline="\n")
    _stage_skill(staging)

    return config, modules


def build(outdir, *, sdist_only=False, wheel_only=False, no_isolation=False):
    with TemporaryDirectory(prefix="fulminate-package-") as temporary:
        staging = Path(temporary) / "source"
        artifacts = Path(temporary) / "dist"
        config, modules = stage_source(staging)
        stem = f"{config['project']['name']}-{config['project']['version']}"

        # With no format flags, build creates the wheel from the verified source layout in the sdist.
        formats = ["--sdist"] if sdist_only else ["--wheel"] if wheel_only else []
        command = [sys.executable, "-m", "build", *formats]
        if no_isolation:
            command.append("--no-isolation")
        subprocess.run([*command, "--outdir", str(artifacts), str(staging)], check=True)
        expected = set()
        if not sdist_only:
            expected.add(f"{stem}-py3-none-any.whl")
        if not wheel_only:
            expected.add(f"{stem}.tar.gz")
        _verify_members([path.name for path in artifacts.iterdir()], expected, "build output")
        wheel_modules = modules | ENTRY_FILES
        for path in artifacts.iterdir():
            _verify_archive(path, stem, wheel_modules)

        outdir.mkdir(parents=True, exist_ok=True)
        for name in sorted(expected):
            shutil.copyfile(artifacts / name, outdir / name)
            print(f"Verified {outdir / name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=PACKAGE / "dist")
    parser.add_argument("--no-isolation", action="store_true", help="Use the preinstalled build backend.")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--sdist", action="store_true")
    formats.add_argument("--wheel", action="store_true")
    args = parser.parse_args()
    try:
        build(args.outdir.resolve(), sdist_only=args.sdist, wheel_only=args.wheel, no_isolation=args.no_isolation)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Package build failed: {exc}\n")


if __name__ == "__main__":
    main()
