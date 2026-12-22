from __future__ import annotations
import importlib
import json
import os
import threading
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any, Callable
from loguru import logger

from Application.modules.catalog_io import dependency_issues, parse_catalog, parse_manifest
from Application.modules.contracts import (
    CatalogEntry,
    ManifestEntry,
    MODULE_STATE_MESSAGES,
    ModuleCatalog,
    ModuleManifest,
    ModuleRecord,
    ModuleState,
    record_from_catalog,
)

REGISTRY_VERSION = 1
SUPPORTED_CATALOG_SCHEMA_VERSION = 1
SUPPORTED_MANIFEST_SCHEMA_VERSION = 1
class ModuleRegistry:
    def __init__(
        self,
        *,
        catalog_path: str | Path | None = None,
        app_root: str | Path | None = None,
        manifest_path: str | Path | None = None,
        packaged: bool | None = None,
        importer: Callable[[str], ModuleType] = importlib.import_module,
    ) -> None:
        self.repo_root = Path(__file__).resolve().parents[2]
        self.catalog_path = Path(catalog_path) if catalog_path else Path(__file__).with_name("catalog.json")
        env_root = str(os.environ.get("FULMINATE_APP_ROOT", "") or "").strip()
        self.app_root = Path(app_root).resolve() if app_root else Path(env_root).resolve() if env_root else self.repo_root
        self.manifest_path = Path(manifest_path) if manifest_path else self.app_root / "module-manifest.json"
        self.packaged = bool(env_root) if packaged is None else bool(packaged)
        self._importer = importer
        self._lock = threading.RLock()
        self._records: tuple[ModuleRecord, ...] | None = None
        self._catalog: ModuleCatalog | None = None
        self._descriptors: dict[str, ModuleType] = {}
        self._forced_broken: dict[str, str] = {}

    def reset(self) -> None:
        with self._lock:
            self._records = None
            self._catalog = None
            self._descriptors.clear()

    def records(self) -> tuple[ModuleRecord, ...]:
        with self._lock:
            if self._records is None:
                self._records = self._resolve()
            return self._records

    def get_record(self, module_id: str) -> ModuleRecord | None:
        return next((record for record in self.records() if record.module_id == module_id), None)

    def has_module(self, module_id: str) -> bool:
        record = self.get_record(module_id)
        return bool(record and record.available)

    def api_response(self) -> dict[str, object]:
        return {
            "schema_version": SUPPORTED_CATALOG_SCHEMA_VERSION,
            "registry_version": REGISTRY_VERSION,
            "modules": [record.to_api_dict() for record in self.records()],
        }

    def log_summary(self) -> None:
        summary = ", ".join(
            f"{record.module_id}={record.state}@{record.version}" for record in self.records()
        )
        logger.info("Optional modules: {}", summary or "none")

    def load_routers(self, module_id: str) -> tuple[Any, ...]:
        return self._load_descriptor_items(module_id, "load_routers")

    def load_activity_sources(self, module_id: str) -> tuple[Any, ...]:
        return self._load_descriptor_items(module_id, "load_activity_sources")

    def load_interaction(self, module_id: str) -> Any | None:
        """Return an available module's workflow integration, without loading its runtime."""
        if not self.has_module(module_id):
            return None
        try:
            return self._descriptors[module_id].load_interaction()
        except Exception as exc:
            self.mark_broken(module_id, exc)
            return None

    def _load_descriptor_items(self, module_id: str, loader_name: str) -> tuple[Any, ...]:
        if not self.has_module(module_id):
            return ()
        try:
            descriptor = self._descriptors[module_id]
            loader = getattr(descriptor, loader_name)
            return tuple(loader())
        except Exception as exc:
            self.mark_broken(module_id, exc)
            return ()

    def mark_broken(self, module_id: str, exc: BaseException) -> None:
        entry = self._entry_by_id(module_id)
        descriptor = entry.descriptor if entry else "unknown"
        version = entry.version if entry else "unknown"
        logger.opt(exception=exc).error(
            "Optional module failed: id={} descriptor={} version={} error={} message={}",
            module_id,
            descriptor,
            version,
            type(exc).__name__,
            exc,
        )
        with self._lock:
            self._forced_broken[module_id] = str(exc)
            self._records = None

    def _entry_by_id(self, module_id: str) -> CatalogEntry | None:
        catalog = self._catalog
        if catalog is None:
            return None
        return next((entry for entry in catalog.modules if entry.module_id == module_id), None)

    def _resolve(self) -> tuple[ModuleRecord, ...]:
        catalog, catalog_issue = self._read_catalog()
        self._catalog = catalog
        manifest, manifest_issue = self._read_manifest()
        entries = catalog.modules if catalog else ()
        manifest_entries = {entry.module_id: entry for entry in manifest.modules} if manifest else {}
        base: dict[str, ModuleRecord] = {}

        for entry in entries:
            state = self._base_state(entry, manifest_entries, catalog_issue, manifest_issue, manifest)
            base[entry.module_id] = record_from_catalog(entry, state)

        cycle_nodes, unknown_dependencies = dependency_issues(entries)
        resolved: dict[str, ModuleRecord] = {}

        def resolve_entry(module_id: str) -> ModuleRecord:
            if module_id in resolved:
                return resolved[module_id]
            entry = next(item for item in entries if item.module_id == module_id)
            record = base[module_id]
            if module_id in cycle_nodes:
                record = record_from_catalog(entry, "broken")
            elif module_id in unknown_dependencies:
                record = record_from_catalog(entry, "dependency_missing")
            elif record.state == "available":
                for requirement in entry.requires:
                    dependency = resolve_entry(requirement)
                    if not dependency.available:
                        record = record_from_catalog(entry, "dependency_missing")
                        break
            resolved[module_id] = record
            return record

        ordered = [resolve_entry(entry.module_id) for entry in entries]
        known_ids = {entry.module_id for entry in entries}
        if manifest:
            for item in manifest.modules:
                if item.module_id in known_ids:
                    continue
                state: ModuleState = (
                    "incompatible"
                    if item.min_registry_version > REGISTRY_VERSION or manifest.registry_version > REGISTRY_VERSION
                    else "broken"
                )
                logger.critical(
                    "Unknown manifest module: id={} version={} min_registry_version={} registry_version={}",
                    item.module_id,
                    item.version,
                    item.min_registry_version,
                    REGISTRY_VERSION,
                )
                ordered.append(
                    ModuleRecord(
                        module_id=item.module_id,
                        display_name=item.module_id,
                        version=item.version,
                        min_registry_version=item.min_registry_version,
                        state=state,
                        available=False,
                        requires=(),
                        message=MODULE_STATE_MESSAGES[state],
                    )
                )
        return tuple(ordered)

    def _base_state(
        self,
        entry: CatalogEntry,
        selected: dict[str, ManifestEntry],
        catalog_issue: ModuleState | None,
        manifest_issue: ModuleState | None,
        manifest: ModuleManifest | None,
    ) -> ModuleState:
        if entry.module_id in self._forced_broken:
            return "broken"
        if catalog_issue:
            return catalog_issue
        if self.packaged and manifest_issue:
            return manifest_issue
        selected_entry = selected.get(entry.module_id)
        if self.packaged and selected_entry is None:
            logger.info("Optional module intentionally absent: {}", entry.module_id)
            return "not_installed"
        if not self.packaged and entry.source_paths:
            source_exists = [(self.repo_root / path).exists() for path in entry.source_paths]
            if not any(source_exists):
                logger.info("Optional module intentionally absent in source: {}", entry.module_id)
                return "not_installed"
            if not all(source_exists) or any(not (self.repo_root / path).exists() for path in entry.requirements_files):
                logger.error("Optional module source is incomplete: {}", entry.module_id)
                return "broken"
        if entry.min_registry_version > REGISTRY_VERSION:
            logger.critical("Catalog module requires newer registry: id={} minimum={} current={}", entry.module_id, entry.min_registry_version, REGISTRY_VERSION)
            return "incompatible"
        if selected_entry:
            if selected_entry.min_registry_version > REGISTRY_VERSION:
                logger.critical("Manifest module requires newer registry: id={} minimum={} current={}", entry.module_id, selected_entry.min_registry_version, REGISTRY_VERSION)
                return "incompatible"
            if selected_entry.version != entry.version:
                logger.critical(
                    "Module version mismatch: id={} catalog={} manifest={}",
                    entry.module_id,
                    entry.version,
                    selected_entry.version,
                )
                return "incompatible"
            if manifest and manifest.registry_version > REGISTRY_VERSION:
                return "incompatible"
        try:
            descriptor = self._importer(entry.descriptor)
            verifier = getattr(descriptor, "verify_installation")
            verifier()
            self._descriptors[entry.module_id] = descriptor
            return "available"
        except ModuleNotFoundError as exc:
            if not self.packaged and exc.name == entry.descriptor:
                logger.info("Optional module intentionally absent in source: {}", entry.module_id)
                return "not_installed"
            self._log_broken(entry, exc)
            return "broken"
        except Exception as exc:
            self._log_broken(entry, exc)
            return "broken"

    @staticmethod
    def _log_broken(entry: CatalogEntry, exc: BaseException) -> None:
        logger.opt(exception=exc).error(
            "Optional module import failed: id={} descriptor={} version={} error={} message={}",
            entry.module_id,
            entry.descriptor,
            entry.version,
            type(exc).__name__,
            exc,
        )

    def _read_catalog(self) -> tuple[ModuleCatalog | None, ModuleState | None]:
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            # Missing optional files affect their owner, not the entire catalog.
            catalog = parse_catalog(raw, self.repo_root, require_paths=False)
        except Exception as exc:
            logger.opt(exception=exc).critical("Optional module catalog is unavailable: {}", exc)
            return None, "broken"
        if catalog.schema_version != SUPPORTED_CATALOG_SCHEMA_VERSION:
            logger.critical("Unsupported module catalog schema: {}", catalog.schema_version)
            return catalog, "incompatible"
        if catalog.registry_version > REGISTRY_VERSION:
            logger.critical("Module catalog requires registry version {}", catalog.registry_version)
            return catalog, "incompatible"
        return catalog, None

    def _read_manifest(self) -> tuple[ModuleManifest | None, ModuleState | None]:
        if not self.packaged:
            return None, None
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            manifest = parse_manifest(raw)
        except Exception as exc:
            logger.opt(exception=exc).critical("Optional module manifest is unavailable: {}", exc)
            return None, "broken"
        if manifest.schema_version != SUPPORTED_MANIFEST_SCHEMA_VERSION:
            logger.critical("Unsupported module manifest schema: {}", manifest.schema_version)
            return manifest, "incompatible"
        if manifest.registry_version > REGISTRY_VERSION:
            logger.critical("Module manifest requires registry version {}; current version is {}", manifest.registry_version, REGISTRY_VERSION)
        return manifest, None

@lru_cache(maxsize=1)
def get_module_registry() -> ModuleRegistry:
    return ModuleRegistry()

def has_module(module_id: str) -> bool:
    return get_module_registry().has_module(module_id)

def reset_module_registry() -> None:
    get_module_registry.cache_clear()
