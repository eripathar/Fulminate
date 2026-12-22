from __future__ import annotations

import re
from pathlib import Path

from loguru import logger

from Application.modules.contracts import CatalogEntry, ManifestEntry, ModuleCatalog, ModuleManifest


_MODULE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_catalog(raw: object, repo_root: Path, *, require_paths: bool = True) -> ModuleCatalog:
    if not isinstance(raw, dict) or not isinstance(raw.get("modules"), list):
        raise ValueError("Catalog must contain a modules list")
    entries: list[CatalogEntry] = []
    seen_ids: set[str] = set()
    owned_paths: set[str] = set()
    for item in raw["modules"]:
        if not isinstance(item, dict):
            raise ValueError("Catalog module entries must be objects")
        module_id = str(item.get("id") or "")
        if not _MODULE_ID_RE.fullmatch(module_id) or module_id in seen_ids:
            raise ValueError(f"Invalid or duplicate module id: {module_id}")
        source_paths = tuple(str(path) for path in item.get("source_paths", []))
        requirement_paths = tuple(str(path) for path in item.get("requirements_files", []))
        for relative in source_paths + requirement_paths:
            target = (repo_root / relative).resolve()
            target.relative_to(repo_root.resolve())
            ownership_key = str(target).casefold()
            if relative in source_paths and ownership_key in owned_paths:
                raise ValueError(f"Source path has multiple owners: {relative}")
            if require_paths and not target.exists():
                raise ValueError(f"Catalog path does not exist: {relative}")
            if relative in source_paths:
                owned_paths.add(ownership_key)
        seen_ids.add(module_id)
        entries.append(
            CatalogEntry(
                module_id=module_id,
                display_name=str(item.get("display_name") or module_id),
                version=str(item.get("version") or ""),
                min_registry_version=int(item.get("min_registry_version", 1)),
                descriptor=str(item.get("descriptor") or ""),
                requires=tuple(str(value) for value in item.get("requires", [])),
                source_paths=source_paths,
                requirements_files=requirement_paths,
            )
        )
    return ModuleCatalog(int(raw.get("schema_version", 0)), int(raw.get("registry_version", 0)), tuple(entries))


def parse_manifest(raw: object) -> ModuleManifest:
    if not isinstance(raw, dict) or not isinstance(raw.get("modules"), list):
        raise ValueError("Manifest must contain a modules list")
    entries = tuple(
        ManifestEntry(
            module_id="captcha-interaction" if str(item["id"]) == "captcha-auto" else str(item["id"]),
            version=str(item["version"]),
            min_registry_version=int(item.get("min_registry_version", 1)),
        )
        for item in raw["modules"]
        if isinstance(item, dict)
    )
    if len(entries) != len(raw["modules"]):
        raise ValueError("Manifest module entries must be objects")
    ids = [entry.module_id for entry in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("Manifest module ids must be unique")
    return ModuleManifest(int(raw.get("schema_version", 0)), int(raw.get("registry_version", 0)), entries)


def dependency_issues(entries: tuple[CatalogEntry, ...]) -> tuple[set[str], set[str]]:
    by_id = {entry.module_id: entry for entry in entries}
    colors = {entry.module_id: "unvisited" for entry in entries}
    stack: list[str] = []
    cycle_nodes: set[str] = set()
    unknown: set[str] = set()

    def visit(module_id: str) -> None:
        colors[module_id] = "visiting"
        stack.append(module_id)
        for requirement in by_id[module_id].requires:
            if requirement not in by_id:
                unknown.add(module_id)
                logger.error("Unknown optional module dependency: module={} requires={}", module_id, requirement)
            elif colors[requirement] == "visiting":
                start = stack.index(requirement)
                cycle = stack[start:] + [requirement]
                cycle_nodes.update(cycle)
                logger.error("Optional module dependency cycle: {}", " -> ".join(cycle))
            elif colors[requirement] == "unvisited":
                visit(requirement)
        stack.pop()
        colors[module_id] = "resolved"

    for entry in entries:
        if colors[entry.module_id] == "unvisited":
            visit(entry.module_id)
    return cycle_nodes, unknown
