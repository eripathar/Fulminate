from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable

from .capabilities import BackendCapabilities, BackendFeature, BackendResolutionPolicy, ExportRenderMode


class BackendName(str, Enum):
    OPENPYXL = "openpyxl"
    XLSXWRITER = "xlsxwriter"
    RUSTPY_XLSXWRITER = "rustpy_xlsxwriter"
    POLARS = "polars"
    PYEXCELERATE = "pyexcelerate"


OPENPYXL_CAPABILITIES = BackendCapabilities(
    name=BackendName.OPENPYXL.value,
    supported_features=frozenset(feature for feature in BackendFeature),
)

_KNOWN_BACKENDS: dict[BackendName, BackendCapabilities] = {
    BackendName.OPENPYXL: OPENPYXL_CAPABILITIES,
}


@dataclass(frozen=True)
class ResolvedExportBackend:
    requested_backend: BackendName
    resolved_backend: BackendName
    render_mode: ExportRenderMode
    capabilities: BackendCapabilities
    fallback_reason: str = ""


def resolve_export_backend(
    *,
    required_features: Iterable[BackendFeature],
    optional_features: Iterable[BackendFeature] = (),
    requested_backend: str | None = None,
    allow_reduced_profile: bool = False,
    policy: BackendResolutionPolicy = BackendResolutionPolicy.AUTO_FALLBACK,
) -> ResolvedExportBackend:
    requested = _normalize_backend_name(requested_backend)
    capabilities = _KNOWN_BACKENDS.get(requested)
    required = set(required_features)
    optional = set(optional_features)
    if capabilities is None:
        return ResolvedExportBackend(
            requested_backend=requested,
            resolved_backend=BackendName.OPENPYXL,
            render_mode=ExportRenderMode.FULL_FIDELITY,
            capabilities=OPENPYXL_CAPABILITIES,
            fallback_reason=f"backend '{requested.value}' is not implemented; using openpyxl",
        )

    missing_required = {feature for feature in required if not capabilities.supports(feature)}
    if not missing_required:
        missing_optional = {feature for feature in optional if not capabilities.supports(feature)}
        if missing_optional and allow_reduced_profile and policy == BackendResolutionPolicy.REDUCED_PROFILE_ALLOWED:
            return ResolvedExportBackend(
                requested_backend=requested,
                resolved_backend=requested,
                render_mode=ExportRenderMode.REDUCED_PROFILE,
                capabilities=capabilities,
                fallback_reason="",
            )
        return ResolvedExportBackend(
            requested_backend=requested,
            resolved_backend=requested,
            render_mode=ExportRenderMode.FULL_FIDELITY,
            capabilities=capabilities,
            fallback_reason="",
        )

    if policy == BackendResolutionPolicy.HARD_ERROR:
        missing_names = ", ".join(sorted(feature.value for feature in missing_required))
        raise ValueError(f"backend '{requested.value}' does not support required export features: {missing_names}")

    return ResolvedExportBackend(
        requested_backend=requested,
        resolved_backend=BackendName.OPENPYXL,
        render_mode=ExportRenderMode.FULL_FIDELITY,
        capabilities=OPENPYXL_CAPABILITIES,
        fallback_reason=f"backend '{requested.value}' lacks required features; using openpyxl",
    )


def _normalize_backend_name(value: str | None) -> BackendName:
    token = str(value or BackendName.OPENPYXL.value).strip().lower()
    for backend_name in BackendName:
        if backend_name.value == token:
            return backend_name
    return BackendName.OPENPYXL
