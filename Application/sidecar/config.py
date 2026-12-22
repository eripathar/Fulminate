from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from Application.processing.ingestion.discovery import detect_gstin_folders

DEFAULT_SIDECAR_HOST = "127.0.0.1"
DEFAULT_SIDECAR_PORT = 8765
_APP_ROOT_ENV = "FULMINATE_APP_ROOT"
_WORKSPACE_APP_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class SidecarAddress:
    host: str
    port: int

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"


def _read_env_port(name: str, default: int) -> int:
    raw = str(os.environ.get(name, "")).strip()
    if not raw:
        return int(default)
    try:
        port = int(raw)
    except ValueError:
        return int(default)
    if 1 <= port <= 65535:
        return port
    return int(default)


def default_sidecar_host() -> str:
    host = str(os.environ.get("SIDECAR_HOST", DEFAULT_SIDECAR_HOST)).strip()
    return host or DEFAULT_SIDECAR_HOST


def default_sidecar_port() -> int:
    return _read_env_port("SIDECAR_PORT", DEFAULT_SIDECAR_PORT)


def resolve_sidecar_address(*, host: str | None = None, port: int | None = None) -> SidecarAddress:
    resolved_host = str(host).strip() if host is not None else default_sidecar_host()
    resolved_host = resolved_host or DEFAULT_SIDECAR_HOST
    if resolved_host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The Fulminate sidecar may bind only to a loopback address.")
    resolved_port = int(port) if port is not None else default_sidecar_port()
    return SidecarAddress(
        host=resolved_host,
        port=resolved_port if 1 <= int(resolved_port) <= 65535 else DEFAULT_SIDECAR_PORT,
    )


def sidecar_base_url(*, host: str | None = None, port: int | None = None) -> str:
    return resolve_sidecar_address(host=host, port=port).base_url


def packaged_runtime_enabled() -> bool:
    return bool(str(os.environ.get(_APP_ROOT_ENV, "") or "").strip())


def local_caller_type() -> str:
    """Packaging paths do not determine the permissions of an explicit Web run."""
    mode = os.environ.get("FULMINATE_RUNTIME_MODE", "").strip()
    if mode and mode not in {"desktop", "web", "development"}:
        raise ValueError("Unknown Fulminate runtime mode.")
    if mode:
        return "tauri" if mode == "desktop" else "browser_dev"
    return "tauri" if packaged_runtime_enabled() else "browser_dev"


def runtime_mode_label(*, app_root: str | Path | None = None) -> str:
    if app_root is not None:
        return "explicit"
    return "packaged" if packaged_runtime_enabled() else "workspace"


def _resolve_packaged_app_root() -> Path | None:
    env_root = str(os.environ.get(_APP_ROOT_ENV, "") or "").strip()
    if not env_root:
        return None

    resolved = Path(env_root).expanduser().resolve()
    if resolved.exists() and resolved.is_dir():
        return resolved

    message = (
        "Fulminate portable root is invalid. "
        f"{_APP_ROOT_ENV} points to '{resolved}', but that folder does not exist."
    )
    logger.error(message)
    raise RuntimeError(message)


def resolve_app_root(app_root: str | Path | None = None) -> Path:
    if app_root is not None:
        return Path(app_root).expanduser().resolve()

    packaged_root = _resolve_packaged_app_root()
    if packaged_root is not None:
        return packaged_root

    if _WORKSPACE_APP_ROOT.exists():
        return _WORKSPACE_APP_ROOT

    logger.warning("Workspace app root could not be derived from code location; falling back to the current working directory")
    return Path.cwd().resolve()


def resolve_default_download_dir(app_root: str | Path | None = None) -> Path:
    resolved_root = resolve_app_root(app_root)
    from Application.storage_paths import checked_path, storage_root
    return checked_path(storage_root(resolved_root), "Downloads")


def resolve_download_dir(
    raw_path: object,
    *,
    app_root: str | Path | None = None,
    reject_relative: bool = False,
) -> Path:
    raw_text = str(raw_path or "").strip()
    if not raw_text:
        return resolve_default_download_dir(app_root)

    candidate = Path(raw_text).expanduser()
    if reject_relative and not candidate.is_absolute():
        raise ValueError("Download directory must be an absolute path.")
    resolved = candidate.resolve()
    expected = resolve_default_download_dir(app_root)
    if resolved != expected:
        raise ValueError("Managed downloads must use the selected storage folder.")
    return expected


def _has_client_download_data(download_dir: Path) -> bool:
    try:
        return bool(detect_gstin_folders(download_dir))
    except Exception:
        return False
