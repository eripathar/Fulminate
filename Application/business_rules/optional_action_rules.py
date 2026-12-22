from __future__ import annotations

from collections.abc import Mapping, Sequence

from Application.business_workflows.processing_launch_workflow import build_missing_download_runs


_DOWNLOAD_ACTION_BY_LABEL = {
    "GSTR3B SysGen PDF": "download_3b_sysgen",
    "GSTR3B PDF": "download_3b_pdf",
    "GSTR2B JSON": "download_2b",
    "GSTR1 ZIP": "download_gstr1",
    "GSTR1 PDF": "download_gstr1_pdf",
    "GSTR3B JSON": "download_3b",
}


def conso_available_actions(
    missing: Mapping[str, Sequence[str]],
    *,
    download_pw: bool,
    download_api: bool,
    allow_proceed: bool,
) -> list[str]:
    actions = ["import_folder"]
    if allow_proceed:
        actions.append("proceed")

    download_actions: list[str] = []
    for label, action in _DOWNLOAD_ACTION_BY_LABEL.items():
        if missing.get(label) and _download_action_is_executable(
            action,
            missing,
            download_pw=download_pw,
            download_api=download_api,
        ):
            download_actions.append(action)
    actions.extend(download_actions)

    active_download_labels = sum(1 for label in _DOWNLOAD_ACTION_BY_LABEL if missing.get(label))
    if active_download_labels > 1 and _download_action_is_executable(
        "download_all",
        missing,
        download_pw=download_pw,
        download_api=download_api,
    ):
        actions.append("download_all")
    actions.append("cancel")
    return actions


def reco_available_actions(
    *,
    return_type: str,
    has_missing_periods: bool,
    download_pw: bool,
    download_api: bool,
    allow_proceed: bool,
) -> list[str]:
    if not has_missing_periods:
        return []
    actions = ["import_folder"]
    if allow_proceed:
        actions.append("proceed")
    normalized = str(return_type or "").strip().upper()
    can_download = download_pw and (normalized in {"GSTR1", "GSTR2B"} or download_api)
    if can_download:
        actions.append("download_missing")
    actions.append("cancel")
    return actions


def _download_action_is_executable(
    action: str,
    missing: Mapping[str, Sequence[str]],
    *,
    download_pw: bool,
    download_api: bool,
) -> bool:
    if not download_pw:
        return False
    runs = build_missing_download_runs(
        action,
        {str(key): [str(value) for value in values] for key, values in missing.items()},
    )
    has_work = False
    for run in runs:
        if not run.periods or (not run.browser_downloads and not run.api_return_types):
            continue
        has_work = True
        api_types = {str(item or "").strip().upper() for item in run.api_return_types}
        if api_types - {"GSTR1", "GSTR2B"} and not download_api:
            return False
    return has_work


__all__ = ["conso_available_actions", "reco_available_actions"]
