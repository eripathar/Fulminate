"""Verified copies and portable progress summary; no download behavior."""
import asyncio
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from Application.business_workflows.private_destinations import checked_destination


def identity(path: Path) -> tuple[int, str]:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return os.fstat(stream.fileno()).st_size, digest


def has_package_files(job: dict) -> bool:
    return any(row["files"] for row in job["rows"].values())


def collect(job: dict, key: str, sources: list[tuple[Path, tuple[int, str]]], group: str) -> None:
    row = job["rows"][key]
    row["sources"] = sources
    row["collection_group"] = group
    for source, expected in sources:
        source = checked_destination(job["client_root"], source)
        if identity(source) != expected:
            raise ValueError("A completed source changed. Run this output again.")
        relative = source.relative_to(job["client_root"])
        target = checked_destination(job["folder"], job["folder"] / group / relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".partial")
        try:
            shutil.copyfile(source, temporary)
            if identity(temporary) != expected or identity(source) != expected:
                raise ValueError("A completed source changed during collection. Run this output again.")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        copied = str(target.relative_to(job["folder"]))
        if copied not in row["files"]:
            row["files"].append(copied)
        row.setdefault("collected", {})[copied] = expected
    row["status"] = "ready"
    row["message"] = ""


def _annual_reco_raw_dir(job: dict) -> Path:
    from Application.path_layout import raw_return_type_dir
    from Application.sidecar.preparation_catalog import PACKAGE_FY

    raw_base = raw_return_type_dir(job["root"], job["gstin_folder"], PACKAGE_FY, "GSTR2B")
    package = job["folder"]
    return checked_destination(package, package / "Raw Returns" / raw_base.relative_to(job["client_root"]) / "Next FY(2026-27) GSTR 2Bs")


def _replace_annual_reco_outputs(package, old_files, changes) -> None:
    """Swap verified outputs. Keep backups if Windows prevents a rollback."""
    existing_targets = []
    for _, target in changes:
        if not target.exists():
            continue
        contents = [checked_destination(package, path) for path in target.rglob("*")] if target.is_dir() else [target]
        existing = [path for path in contents if path.is_file()]
        if not existing or any(identity(path) != old_files.get(str(path.relative_to(package))) for path in existing):
            raise ValueError("The previous Reco output changed. Start a new package to preserve it.")
        existing_targets.append(target)
    backup_dir = checked_destination(package.parent, Path(tempfile.mkdtemp(prefix=".annual-reco-backup-", dir=package.parent)))
    backups, published = [], []
    try:
        for index, target in enumerate(existing_targets):
            backup = backup_dir / str(index)
            target.replace(backup)
            backups.append((backup, target))
        for source, target in changes:
            if source is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)
                published.append((target, source))
    except OSError:
        for target, source in reversed(published):
            target.replace(source)
        for backup, target in reversed(backups):
            backup.replace(target)
        shutil.rmtree(backup_dir)
        raise
    shutil.rmtree(backup_dir, ignore_errors=True)


def retire_annual_reco(job: dict) -> None:
    """Remove this run's old Reco from the package before replacing its 8A working paper."""
    from Application.sidecar.preparation_catalog import ANNUAL_RECO_KEY

    row = job["rows"][ANNUAL_RECO_KEY]
    old_files = row.get("collected", {})
    if not old_files:
        return
    package = job["folder"]
    workbook = next((name for name in old_files if Path(name).parts[0] == "Reco"), None)
    changes = [(None, _annual_reco_raw_dir(job))]
    if workbook:
        changes.append((None, checked_destination(package, package / workbook)))
    _replace_annual_reco_outputs(package, old_files, changes)
    row.update(status="waiting", files=[], collected={})


async def publish_annual_reco(job: dict, output: Path, expected: tuple[int, str], raw: list) -> None:
    """Stage the workbook and its optional next-FY copies before publishing either."""
    from Application.path_layout import raw_return_type_dir
    from Application.sidecar.preparation_catalog import ANNUAL_RECO_KEY
    from Application.sidecar.preparation_jobs import check_stop, verify_binding

    from Application.sidecar.reco_coordination import reco_job_manager

    output = checked_destination(reco_job_manager.store.root, output)
    row = job["rows"][ANNUAL_RECO_KEY]
    package = job["folder"]
    old_files = row.get("collected", {})
    workbook_name = next((name for name in old_files if Path(name).parts[0] == "Reco"),
                         str(Path("Reco") / output.name))
    workbook = checked_destination(package, package / workbook_name)
    next_dir = _annual_reco_raw_dir(job)
    next_source = raw_return_type_dir(job["root"], job["gstin_folder"], "2026-27", "GSTR2B")
    package.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".annual-reco-", dir=package.parent) as scratch:
        staging = Path(scratch)
        files, targets = await asyncio.to_thread(
            _stage_annual_reco_outputs, package, staging, workbook, output, expected, raw, next_dir, next_source,
        )
        await verify_binding(job)
        check_stop(job)
        await asyncio.to_thread(_replace_annual_reco_outputs, package, old_files, targets)
    row.update(status="ready", message="", files=list(files), collected=files)


def _stage_annual_reco_outputs(package, staging, workbook, output, expected, raw, next_dir, next_source):
    staged_workbook = staging / "workbook.xlsx"
    shutil.copyfile(output, staged_workbook)
    if identity(staged_workbook) != expected:
        raise ValueError("The reconciliation workbook changed before collection.")
    files = {str(workbook.relative_to(package)): expected}
    targets = [(staged_workbook, workbook)]
    if raw:
        staged_raw = staging / "raw"
        staged_raw.mkdir()
        for original, source, fingerprint in raw:
            relative = original.relative_to(next_source) if original.is_relative_to(next_source) else Path(original.name)
            copy = checked_destination(staged_raw, staged_raw / relative)
            copy.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as reader, copy.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            if identity(copy) != fingerprint:
                raise ValueError("A staged GSTR 2B file changed before collection.")
            files[str((next_dir / relative).relative_to(package))] = fingerprint
        targets.append((staged_raw, next_dir))
    return files, targets


def write_summary(job: dict) -> None:
    if not has_package_files(job):
        return
    lines = ["Annual Package", "Requested FY: 2025-26", "Status: " + job["status"],
             "Notices Status scope: All Years", ""]
    for key, row in job["rows"].items():
        lines.extend([row["label"] + " — " + row["status"], row.get("message", "")])
        lines.extend("  " + path for path in row["files"])
        lines.extend("  " + note for note in row.get("notes", []))
        if key.startswith("conso:"):
            lines.append("  Validation: " + str(job["selection"].conso_validation[key.split(":")[1]]))
    for label, periods in job.get("missing", {}).items():
        lines.append("Missing/corrupt " + label + ": " + ", ".join(periods))
    path = checked_destination(job["folder"], job["folder"] / "Package_Summary.txt")
    temporary = path.with_suffix(".partial")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(path)
