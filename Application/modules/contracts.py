from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, TypeAlias


ModuleState: TypeAlias = Literal[
    "available",
    "not_installed",
    "dependency_missing",
    "broken",
    "incompatible",
]

@dataclass(frozen=True)
class ModuleRecord:
    module_id: str
    display_name: str
    version: str
    min_registry_version: int
    state: ModuleState
    available: bool
    requires: tuple[str, ...]
    message: str

    def to_api_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["id"] = payload.pop("module_id")
        payload["requires"] = list(self.requires)
        return payload


@dataclass(frozen=True)
class CatalogEntry:
    module_id: str
    display_name: str
    version: str
    min_registry_version: int
    descriptor: str
    requires: tuple[str, ...]
    source_paths: tuple[str, ...]
    requirements_files: tuple[str, ...]


@dataclass(frozen=True)
class ActivitySource:
    source_type: str
    title: str
    store: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class ModuleCatalog:
    schema_version: int
    registry_version: int
    modules: tuple[CatalogEntry, ...]


@dataclass(frozen=True)
class ManifestEntry:
    module_id: str
    version: str
    min_registry_version: int


@dataclass(frozen=True)
class ModuleManifest:
    schema_version: int
    registry_version: int
    modules: tuple[ManifestEntry, ...]


MODULE_STATE_MESSAGES: dict[ModuleState, str] = {
    "available": "",
    "not_installed": "Module is not installed.",
    "dependency_missing": "A required module is unavailable.",
    "broken": "Module installation is damaged.",
    "incompatible": "Module version is incompatible.",
}


def record_from_catalog(entry: CatalogEntry, state: ModuleState) -> ModuleRecord:
    return ModuleRecord(
        module_id=entry.module_id,
        display_name=entry.display_name,
        version=entry.version,
        min_registry_version=entry.min_registry_version,
        state=state,
        available=state == "available",
        requires=entry.requires,
        message=MODULE_STATE_MESSAGES[state],
    )
