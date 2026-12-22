"""Package the legacy Reco skill or plugin (engine sources plus pure-Python helpers) from the release wheel."""
import argparse
from email.parser import BytesParser
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


if __package__:
    from .. import build_package
else:
    # The shared package builder lives one folder up; append so legacy modules keep precedence.
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    import build_package


REPO = build_package.REPO
SKILL = Path(__file__).resolve().parent / "fulminate-reco"
# These are the existing kit's helper libraries, including Loguru's Windows dependencies.
BUNDLED_HELPERS = ("loguru", "xlrd", "defusedxml", "rapidfuzz", "colorama", "win32-setctime", "packaging")
FORBIDDEN_SUFFIXES = {".whl", ".zip", ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe"}
SKILL_FILES = {"run.py", "agents/openai.yaml"}
RELEASE_FILES = SKILL_FILES | {"SKILL.md", "runtime.json", "LICENSE", "THIRD_PARTY_NOTICES.md"}
CANONICAL_SKILL = REPO / "plugins/fulminate-reco/skills/fulminate-reco/SKILL.md"
# The legacy launcher checks its bundled runtime itself and has no setup or selftest command.
LEGACY_SKILL_CHANGES = (
    ("| \"Show me a demo first.\" | `selftest` (launcher only; fictional data) |\n", ""),
    ("| `setup_required` (3) | Present `user_message`, obtain explicit approval, run the supplied `next_step` command and rerun the original command. |\n", ""),
    ("For setup failures, follow First-time setup.", "For runtime failures, follow Runtime."),
    ("Handle setup failures as described above", "Handle runtime failures as described above"),
)
LEGACY_RUNTIME = (
    "## Runtime\n\n"
    "The launcher checks its runtime automatically; it has no `setup` or `selftest` command. `doctor --json` is "
    "optional troubleshooting. A source-installed skill needs a compatible installed Fulminate package; otherwise "
    "obtain the bundled release ZIP. Report setup failures; where installation is permitted, explain the returned "
    "requirements and obtain consent before standard Python packaging commands. Never bypass environment "
    "restrictions.\n\n"
)
PLUGIN_MANIFEST = ".claude-plugin/plugin.json"
PLUGIN_SKILL = "skills/fulminate-reco"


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
    # Hosts always scan the plugin's skills/ folder; a custom skills path would only add duplicates.
    if (not isinstance(manifest, dict) or manifest.get("name") != "fulminate-reco"
            or manifest.get("version") != plugin_version(version) or "skills" in manifest):
        raise ValueError("The plugin manifest must use the default skills folder and match the wheel version.")


def archive_name(version, *, plugin=False):
    if plugin:
        return f"fulminate-reco-plugin-legacy-{plugin_version(version)}.zip"
    return f"fulminate-reco-skill-legacy-{version}-prealpha.zip"


def legacy_skill_text():
    """Derive the legacy instructions from the canonical Reco skill; only runtime guidance differs."""
    text = CANONICAL_SKILL.read_text(encoding="utf-8").replace("\r\n", "\n")
    for old, new in LEGACY_SKILL_CHANGES:
        if text.count(old) != 1:
            raise ValueError("The canonical Reco skill changed; update the legacy runtime guidance.")
        text = text.replace(old, new)
    start = text.find("## First-time setup\n")
    end = text.find("For an installed package without the skill launcher", start)
    if start < 0 or end < 0 or "\n## " in text[start + 1:end]:
        raise ValueError("The canonical Reco skill changed; update the legacy runtime guidance.")
    return text[:start] + LEGACY_RUNTIME + text[end:]


def wheel_engine(wheel):
    """Read the wheel package and its runtime distribution metadata."""
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        metadata_files = [name for name in names if re.fullmatch(r"fulminate-[^/]+\.dist-info/METADATA", name)]
        if len(metadata_files) != 1 or len(set(names)) != len(names):
            raise ValueError("Expected one Fulminate wheel distribution and unique members.")
        metadata_file = metadata_files[0]
        headers = BytesParser().parsebytes(archive.read(metadata_file), headersonly=True)
        version = headers["Version"]
        stem = f"fulminate-{version}"
        if (headers["Name"] != "fulminate" or metadata_file != f"{stem}.dist-info/METADATA"
                or wheel.name != f"{stem}-py3-none-any.whl"):
            raise ValueError("Fulminate wheel filename and distribution metadata differ.")
        files = {}
        for name in names:
            if not (name.startswith("fulminate/") or name == metadata_file):
                continue
            relative = PurePosixPath(name)
            if (relative.as_posix() != name or ".." in relative.parts or "\\" in name or ":" in name
                    or any(part.rstrip(" .") != part for part in relative.parts)):
                raise ValueError(f"Invalid wheel engine path: {name}")
            files[f"lib/{name}"] = archive.read(name)
        if not {f"lib/{name}" for name in build_package.ENTRY_FILES}.issubset(files):
            raise ValueError("The wheel is missing the Fulminate entrypoints.")
    return version, headers.get_all("Requires-Dist", []), files


def checked_resource(name):
    # The wheel's command help includes a Markdown copy of the skill instructions.
    return name == "run.py" or (name.startswith("lib/") and name != f"lib/{build_package.SKILL_RESOURCE}")


def helper_requirements():
    config = tomllib.loads((build_package.PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    lock = (REPO / "packages/standalone-reco/requirements.lock").read_text(encoding="utf-8")
    pins = dict(re.findall(r"^([\w.-]+)==([^\s\\]+)", lock, re.M))
    return [f"{name}=={pins[name]}" for name in BUNDLED_HELPERS if name != "packaging"] + [
        config["tool"]["fulminate-skill"]["helper-requirement"]]


def vendor_helpers(destination, config):
    """Copy installed pure-Python helpers at the existing locked versions."""
    from packaging.requirements import Requirement

    lock = (REPO / "packages/standalone-reco/requirements.lock").read_text(encoding="utf-8")
    pins = dict(re.findall(r"^([\w.-]+)==([^\s\\]+)", lock, re.M))
    helper = Requirement(config["tool"]["fulminate-skill"]["helper-requirement"])
    notices = []
    versions = {}
    legal_register = (REPO / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
    for name in BUNDLED_HELPERS:
        distribution = metadata.distribution(name)
        if name == helper.name:
            compatible = distribution.version in helper.specifier
        else:
            compatible = distribution.version == pins.get(name)
        if not compatible:
            raise ValueError(f"Build helper {name} does not match its declared version.")
        versions[name] = distribution.version
        package = name.replace("-", "_")
        legal = []
        for entry in distribution.files or []:
            relative = PurePosixPath(str(entry).replace("\\", "/"))
            if relative.is_absolute() or ".." in relative.parts or "__pycache__" in relative.parts:
                continue
            source = Path(distribution.locate_file(entry))
            if not source.is_file():
                continue
            if any(word in relative.name.lower() for word in ("license", "copying", "notice")) and source.suffix != ".py":
                legal.append(source.read_text(encoding="utf-8", errors="strict"))
            is_python = relative.parts[0] == package and source.suffix == ".py"
            is_metadata = relative.parts[0].endswith(".dist-info") and relative.name == "METADATA"
            if not (is_python or is_metadata) or any(part in {"tests", "test"} for part in relative.parts):
                continue
            target = destination / "skill-support" / relative if name == "packaging" else destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        if not legal:
            # Some installed wheels omit their licence file. Reuse the reviewed public register.
            owner = f"`python:{name}@{distribution.version}`"
            blocks = re.split(r'(?m)^<a id="(?:license|notice)-\d+"></a>\n', legal_register)
            for block in blocks:
                if owner in block.split("```", 1)[0]:
                    match = re.search(r"```text\n(.*?)\n```", block, re.S)
                    if match:
                        legal.append(match.group(1))
        if not legal:
            raise ValueError(f"No complete licence text is available for {name}.")
        notices.append(f"## {name} {distribution.version}\n\n" + "\n\n".join(legal))
    return versions, "# Bundled third-party notices\n\n" + "\n\n".join(notices)


def validate_archive(path, wheel):
    wheel_version, _, engine = wheel_engine(wheel)
    is_plugin = path.name.startswith("fulminate-reco-plugin-")
    skill_path = PLUGIN_SKILL if is_plugin else "fulminate-reco"
    prefix = f"{skill_path}/"
    expected_name = archive_name(wheel_version, plugin=is_plugin)
    if path.name != expected_name:
        raise ValueError("Archive name and engine version differ.")
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Duplicate members or corrupt archive contents.")
        if is_plugin:
            if PLUGIN_MANIFEST not in names:
                raise ValueError("The plugin manifest is missing.")
            if any(not re.fullmatch(r"[A-Za-z0-9_ ./(),-]+", name) or len(name.split("/")) > 12
                   or len(name) > 472 or any(len(part) > 255 for part in name.split("/")) for name in names):
                raise ValueError("The plugin contains a path that exceeds the plugin upload rules.")
            if len(names) > 5000 or sum(item.file_size for item in archive.infolist()) > 200_000_000:
                raise ValueError("The plugin exceeds the upload file count or size limit.")
            plugin_manifest(archive.read(PLUGIN_MANIFEST), wheel_version)
            names.remove(PLUGIN_MANIFEST)
        for name in names:
            relative = PurePosixPath(name)
            if (relative.is_absolute() or ".." in relative.parts or "\\" in name
                    or relative.as_posix() != name or not name.startswith(prefix)
                    or relative.suffix.lower() in FORBIDDEN_SUFFIXES):
                raise ValueError(f"Unsupported skill archive member: {name}")
        skills = [n for n in names if PurePosixPath(n).name.lower() == "skill.md"]
        if skills != [prefix + "SKILL.md"]:
            raise ValueError("The portable archive must contain exactly one skill entrypoint.")
        members = {name.removeprefix(prefix) for name in names}
        vendor = {name for name in members if name.startswith("lib/vendor/")}
        build_package._verify_members(list(members), RELEASE_FILES | set(engine) | vendor, path.name)
        manifest = json.loads(archive.read(prefix + "runtime.json"))
        if manifest["version"] != wheel_version:
            raise ValueError("The runtime manifest and wheel versions differ.")
        instructions = archive.read(skills[0]).decode("utf-8").replace("\r\n", "\n")
        frontmatter, separator, _ = instructions.partition("\n---\n")
        requirements = re.findall(r'^[ \t]*engine-requirement:[ \t]*"([^"]+)"[ \t]*$', frontmatter, re.M)
        if not instructions.startswith("---\n") or not separator or requirements != [f"fulminate=={wheel_version}"]:
            raise ValueError("The skill and engine versions differ.")
        if instructions != legacy_skill_text():
            raise ValueError("The skill instructions differ from the canonical Reco skill.")
        expected = {name for name in members if checked_resource(name)}
        build_package._verify_members(list(manifest["files"]), expected, "runtime manifest")
        for name, digest in manifest["files"].items():
            if hashlib.sha256(archive.read(prefix + name)).hexdigest() != digest:
                raise ValueError(f"Source integrity check failed: {name}")
        for name, data in engine.items():
            if archive.read(prefix + name) != data:
                raise ValueError(f"Skill engine differs from the release wheel: {name}")
        report = {"version": manifest["version"], "files": len(archive.infolist()), "skill_count": len(skills),
                  "skill_path": skill_path, "bytes": path.stat().st_size}
        if is_plugin:
            report["plugin_version"] = plugin_version(wheel_version)
        else:
            report["gemini_file_count_compatible"] = len(names) <= 100
        return report


def build(outdir, wheel, *, plugin=False):
    config = tomllib.loads((build_package.PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    version, dependencies, engine = wheel_engine(wheel)
    if version != config["project"]["version"]:
        raise ValueError("The wheel and current release versions differ.")
    with TemporaryDirectory(prefix="fulminate-skill-build-") as temporary:
        root = Path(temporary)
        skill = root / (PLUGIN_SKILL if plugin else "fulminate-reco")
        for name, data in engine.items():
            target = skill / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        for relative in SKILL_FILES:
            target = skill / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SKILL / relative, target)
        (skill / "SKILL.md").write_text(legacy_skill_text(), encoding="utf-8", newline="\n")
        shutil.copyfile(REPO / "LICENSE", skill / "LICENSE")
        versions, notices = vendor_helpers(skill / "lib/vendor", config)
        (skill / "THIRD_PARTY_NOTICES.md").write_text(notices, encoding="utf-8", newline="\n")
        requirements = [*dependencies, config["tool"]["fulminate-skill"]["helper-requirement"]]
        staged = {path.relative_to(skill).as_posix(): path for path in sorted(skill.rglob("*")) if path.is_file()}
        files = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                 for name, path in staged.items() if checked_resource(name)}
        manifest = {"version": version, "requirements": requirements, "bundled_helpers": versions, "files": files}
        (skill / "runtime.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        files_to_archive = sorted(path for path in skill.rglob("*") if path.is_file())
        if plugin:
            manifest_path = root / PLUGIN_MANIFEST
            data = build_package.plugin_manifest_bytes()
            plugin_manifest(data, version)
            manifest_path.parent.mkdir()
            manifest_path.write_bytes(data)
            files_to_archive.insert(0, manifest_path)
        artifact = root / archive_name(version, plugin=plugin)
        with ZipFile(artifact, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for path in files_to_archive:
                entry = ZipInfo(path.relative_to(root).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, path.read_bytes())
        validate_archive(artifact, wheel)
        outdir.mkdir(parents=True, exist_ok=True)
        destination = outdir / artifact.name
        shutil.copyfile(artifact, destination)
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        destination.with_suffix(".zip.sha256").write_text(f"{digest}  {destination.name}\n", encoding="utf-8")
        return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=build_package.PACKAGE / "dist")
    parser.add_argument("--wheel", type=Path, help="The already-built Fulminate release wheel.")
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--plugin", action="store_true", help="Build the installable plugin ZIP.")
    parser.add_argument("--helper-requirements", action="store_true")
    args = parser.parse_args()
    try:
        if args.helper_requirements:
            print("\n".join(helper_requirements()))
            sys.exit(0)
        if args.wheel is None:
            parser.error("--wheel is required to build or validate a skill archive.")
        artifact = args.validate or build(args.outdir.resolve(), args.wheel, plugin=args.plugin)
        print(json.dumps({"archive": str(artifact), **validate_archive(artifact, args.wheel)}))
    except (OSError, ValueError, metadata.PackageNotFoundError) as exc:
        parser.exit(1, f"Skill build failed: {exc}\n")
