"""Verify the distributed Setup Lite Portable ZIPs before extracting or running their contents."""

import argparse
import hashlib
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath

VARIANTS = ("Desktop", "WebServer")
ARCHIVE_NAME = re.compile(
    r"fulminate-(desktop|webserver)-setup-lite-portable-win-x64-v(\d+\.\d+\.\d+(?:a\d+-prealpha|-[0-9A-Za-z.-]+)?)\.zip"
)


def verified_archives(root, expected):
    if not expected or not set(expected) <= set(VARIANTS):
        raise ValueError("Expected at least one known Setup Lite Portable variant")
    archives = {}
    versions = set()
    for archive in sorted(root.glob("*.zip")):
        match = ARCHIVE_NAME.fullmatch(archive.name)
        if not match:
            raise ValueError(f"Unexpected artifact: {archive.name}")
        variant, version = match.groups()
        variant = {"desktop": "Desktop", "webserver": "WebServer"}[variant]
        if variant in archives:
            raise ValueError(f"Multiple archives for {variant}")
        digest = expected.get(variant, "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Expected SHA-256 missing or invalid for {variant}")
        with archive.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != digest:
            raise ValueError(f"SHA-256 mismatch for {variant}")
        record = archive.with_suffix(".zip.sha256")
        if record.exists() and record.read_text(encoding="utf-8").strip() != f"{actual}  {archive.name}":
            raise ValueError(f"Invalid checksum record for {variant}")
        archives[variant] = archive
        versions.add(version)
    if set(archives) != set(expected) or len(versions) != 1:
        raise ValueError("Expected exactly the selected Setup Lite Portable archives at the same version")
    return archives


def extract_archive(archive, destination):
    required = {
        "Application/sidecar/runner.py",
        "fulminate.cmd",
        "module-manifest.json",
        "README-Setup-Lite-Portable.md",
        "LICENSE",
        "THIRD_PARTY_LICENSES.md",
        "PRIVACY.md",
        "DISCLAIMER.md",
        "runtime-setup/bootstrap.txt",
        "runtime-setup/check_python_trust.py",
        "runtime-setup/check_runtime.py",
        "runtime-setup/manifest.json",
        "runtime-setup/runtime-setup.ps1",
        "runtime-setup/requirements.lock",
        "ui/dist-remote/index.html",
        "ui/dist-remote/.vite/manifest.json",
    }
    match = ARCHIVE_NAME.fullmatch(archive.name)
    if not match:
        raise ValueError(f"Unexpected artifact: {archive.name}")
    desktop = match[1] == "desktop"
    stage_version = re.sub(r"^(\d+\.\d+\.\d+)a(\d+)-prealpha$", r"\1-alpha.\2", match[2])
    folder = f"Fulminate-{'Desktop' if desktop else 'WebServer'}-Setup-Lite-Portable-win-x64-v{stage_version}"
    variant_files = {"Fulminate.exe", "First_time_setup.exe"} if desktop else {
        "StartFulminate.bat", "ui/dist-local/index.html"
    }
    forbidden_files = {"StartFulminate.bat"} if desktop else {
        "Fulminate.exe", "First_time_setup.exe"
    }
    prohibited_parts = {
        "python", "site-packages", "node_modules", "wheels", "playwright-browsers",
        "app_data", "logs", "__pycache__", ".git", "target",
    }
    seen = set()
    files = set()
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            raw = entry.filename.rstrip("/")
            path = PurePosixPath(raw)
            parts = path.parts
            mode = entry.external_attr >> 16
            if (
                not parts or parts[0] != folder or raw != path.as_posix()
                or any(
                    part in {".", ".."} or ":" in part or "\\" in part
                    or part.endswith((".", " ")) or part.startswith(".fulminate-")
                    for part in parts
                )
                or stat.S_ISLNK(mode) or raw.casefold() in seen
            ):
                raise ValueError(f"Invalid ZIP entry: {entry.filename}")
            seen.add(raw.casefold())
            relative = "/".join(parts[1:])
            if (
                prohibited_parts.intersection(part.casefold() for part in parts[1:])
                or any(
                    part.casefold() == "downloads"
                    and (index != 2 or parts[1:3] != ("Application", "downloads"))
                    for index, part in enumerate(parts[1:], start=1)
                )
                or path.suffix.lower() in {".whl", ".nupkg", ".pyc", ".pyo", ".log", ".sqlite3"}
                or path.name.casefold() in {"app_settings.txt", "app_settings.json", "cookies.json"}
            ):
                raise ValueError(f"Unexpected runtime or private content: {entry.filename}")
            if not entry.is_dir():
                files.add(relative)
        missing = (required | variant_files) - files
        if missing or forbidden_files & files:
            raise ValueError(f"Invalid archive layout for {archive.name}: missing {sorted(missing)}")
        package.extractall(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--desktop-sha256")
    parser.add_argument("--webserver-sha256")
    parser.add_argument("--destination", required=True, type=Path)
    arguments = parser.parse_args()
    expected = {variant: digest for variant, digest in (
        ("Desktop", arguments.desktop_sha256), ("WebServer", arguments.webserver_sha256),
    ) if digest is not None}
    archives = verified_archives(arguments.artifacts, expected)
    arguments.destination.mkdir(parents=True, exist_ok=False)
    for variant, archive in archives.items():
        extract_archive(archive, arguments.destination)
        print(f"{variant}: verified and extracted {archive.name}", flush=True)


if __name__ == "__main__":
    main()
