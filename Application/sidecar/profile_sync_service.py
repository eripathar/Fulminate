from __future__ import annotations

from pathlib import Path
from typing import Awaitable, Callable, Dict, Optional

from loguru import logger

from Application.browser_core.client_profile_store import (
    load_profile_snapshot,
    registration_date_from_snapshot,
    save_profile_snapshot,
)
from Application.path_layout import client_profile_path

ProgressCallback = Callable[[str], None]


def get_profile_requirement(*, download_dir: Path, gstin_folder: str, gstin: str) -> tuple[str, str]:
    folder = str(gstin_folder or gstin or "").strip()
    if not folder:
        return "missing", "Client profile is not available yet."

    snapshot = load_profile_snapshot(Path(download_dir) / folder)
    if not snapshot:
        return "missing", "Client profile is missing. Download client profile now?"

    registration_date = registration_date_from_snapshot(snapshot)
    if not registration_date:
        return "incomplete", "Client profile is incomplete. Download client profile now?"

    return "ready", "Client profile is ready."


def _merge_profile_sections(payload: Dict[str, object], api_payload: Dict[str, object]) -> Dict[str, object]:
    for section in ("identity", "jurisdiction", "compliance"):
        src = api_payload.get(section, {}) if isinstance(api_payload.get(section), dict) else {}
        dst = payload.get(section, {}) if isinstance(payload.get(section), dict) else {}
        for key, value in src.items():
            if section == "identity" and key == "registration_date":
                continue
            if (dst.get(key) is None or str(dst.get(key) or "").strip() == "") and value is not None:
                dst[key] = value
        payload[section] = dst
    return payload


async def sync_profile_headless(
    downloader,
    *,
    progress_callback: Optional[ProgressCallback] = None,
    navigate_home_fn: Optional[Callable[[], Awaitable[None]]] = None,
) -> dict[str, str]:
    def emit(message: str) -> None:
        if progress_callback:
            try:
                progress_callback(str(message or ""))
            except Exception:
                pass

    folder = str(getattr(downloader, "gstin_folder", "") or getattr(downloader, "gstin", "") or "").strip()
    if not folder:
        raise RuntimeError("Client folder is not available for profile sync.")

    from Application.business_rules.gstin_validation import normalize_gstin
    from Application.browser_core.gst_session_identity import verify_active_gst_identity
    expected = normalize_gstin(getattr(downloader, "gstin", ""))
    if expected:
        await verify_active_gst_identity(downloader, expected)

    download_dir = Path(getattr(downloader, "download_dir", ".")).expanduser().resolve()
    profile_fp = client_profile_path(download_dir, folder)

    emit("Opening profile page...")
    payload = None
    last_error: Optional[Exception] = None
    for attempt in range(1, 3):
        try:
            payload = await downloader._capture_profile_payload(modal=None)
            break
        except Exception as exc:
            last_error = exc
            logger.warning(f"Headless profile sync attempt {attempt}/2 failed: {exc}")
            emit(f"Retrying profile page ({attempt}/2 failed)...")
            if attempt < 2 and navigate_home_fn is not None:
                try:
                    await navigate_home_fn()
                except Exception:
                    pass

    if not payload:
        raise RuntimeError(str(last_error or RuntimeError("Profile payload is empty")))

    emit("Reading profile API details...")
    api_payload = await downloader._capture_profile_payload_via_api(modal=None)
    if expected and isinstance(api_payload, dict) and api_payload and normalize_gstin(api_payload.get("identity", {}).get("gstin")) != expected:
        raise RuntimeError("The profile API does not match the selected GST client. The saved profile was kept unchanged.")
    if api_payload and isinstance(api_payload, dict):
        payload = _merge_profile_sections(payload, api_payload)

    if expected and normalize_gstin(payload.get("identity", {}).get("gstin")) != expected:
        raise RuntimeError("The captured profile does not match the selected GST client. The saved profile was kept unchanged.")

    existing_profile = load_profile_snapshot(download_dir / folder)
    existing_contacts = existing_profile.get("contacts", {}) if isinstance(existing_profile, dict) else {}
    captured_contacts = payload.get("contacts", {}) if isinstance(payload.get("contacts"), dict) else {}
    if any(existing_contacts.get(key) and not captured_contacts.get(key)
           for key in ("promoters_partners", "authorized_signatories")):
        raise RuntimeError("Profile contacts were not captured; the existing saved profile was kept unchanged.")

    emit("Saving client profile...")
    target = download_dir / folder
    result = save_profile_snapshot(
        target,
        payload,
        source={
            "system": "gst_portal_playwright",
            "page": "myprofile",
            "collector_version": "react-sidecar-1.0.0",
        },
    )
    warning = ""

    try:
        emit("Downloading registration certificate...")
        await downloader._download_registration_certificate(modal=None)
    except Exception as exc:
        cert_warning = f"Registration certificate download failed: {exc}"
        logger.warning(cert_warning)
        warning = f"{warning} {cert_warning}".strip()

    emit("Client profile saved.")
    return {
        "state": "warning" if warning else "completed",
        "message": "Client profile downloaded successfully.",
        "warning": warning,
    }


async def sync_profile_with_warning_fallback(
    downloader,
    *,
    progress_callback: Optional[ProgressCallback] = None,
    navigate_home_fn: Optional[Callable[[], Awaitable[None]]] = None,
) -> dict[str, str]:
    try:
        return await sync_profile_headless(
            downloader,
            progress_callback=progress_callback,
            navigate_home_fn=navigate_home_fn,
        )
    except Exception as exc:
        warning = f"Profile sync failed: {exc}. Continuing without profile sync."
        logger.warning(warning)
        folder = str(getattr(downloader, "gstin_folder", "") or getattr(downloader, "gstin", "") or "").strip()
        download_dir = Path(getattr(downloader, "download_dir", ".")).expanduser().resolve()
        profile_fp = client_profile_path(download_dir, folder) if folder else None
        if folder and profile_fp and not profile_fp.exists():
            try:
                payload = downloader._build_minimal_profile_payload()
                save_profile_snapshot(
                    download_dir / folder,
                    payload,
                    source={
                        "system": "gst_portal_playwright",
                        "page": "myprofile_fallback",
                        "collector_version": "react-sidecar-1.0.0",
                    },
                )
            except Exception:
                pass
        return {
            "state": "warning",
            "message": "Client profile sync finished with warnings.",
            "warning": warning,
        }
