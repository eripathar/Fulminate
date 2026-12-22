from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


_BROWSER_PATHS = {
    "edge": ("Microsoft", "Edge", "Application", "msedge.exe"),
    "chrome": ("Google", "Chrome", "Application", "chrome.exe"),
}
_ENVIRONMENT_ROOTS = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")


def system_browser_candidates(
    browser_choice: str,
    *,
    environment: Mapping[str, str] | None = None,
) -> list[Path]:
    parts = _BROWSER_PATHS.get(str(browser_choice or "").strip().lower())
    if parts is None:
        return []
    values = environment if environment is not None else os.environ
    candidates: list[Path] = []
    for name in _ENVIRONMENT_ROOTS:
        raw_root = str(
            values.get(name) or (values.get("LocalAppData") if name == "LOCALAPPDATA" else "") or ""
        ).strip()
        if raw_root:
            candidates.append(Path(raw_root).joinpath(*parts))
    return candidates


def resolve_system_browser(
    browser_choice: str,
    *,
    environment: Mapping[str, str] | None = None,
) -> Path | None:
    requested = str(browser_choice or "").strip().lower()
    seen: set[str] = set()
    for choice in (requested, "edge", "chrome"):
        if choice in seen:
            continue
        seen.add(choice)
        for candidate in system_browser_candidates(choice, environment=environment):
            if candidate.is_file():
                return candidate
    return None


def system_browser_available(browser_choice: str) -> bool:
    return any(candidate.is_file() for candidate in system_browser_candidates(browser_choice))
