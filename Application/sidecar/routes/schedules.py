from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from Application.sidecar.folder_open import open_file_with_default, open_path_in_front
from Application.sidecar.security import require_scope
from Application.sidecar.task_access import require_schedule_access, require_task_access
from Application.tool_runtime.artifact_registry import ArtifactAccessError
from Application.tool_runtime.runtime import ToolRuntime
from Application.tool_runtime.schedule_summary import build_schedule_occurrence_summary


router = APIRouter(
    prefix="/api/schedules",
    tags=["schedules"],
    dependencies=[Depends(require_scope("ui:ordinary"))],
)


def _runtime(request: Request) -> ToolRuntime:
    runtime = getattr(request.app.state, "tool_runtime", None)
    if not isinstance(runtime, ToolRuntime):
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    return runtime


async def _authorize_occurrence(request: Request, runtime: ToolRuntime, schedule_id: str, occurrence_id: str):
    """Run's own Task access when it has one."""
    await require_schedule_access(request, schedule_id)
    occurrence = await runtime.schedules.store.occurrence(occurrence_id)
    if occurrence is None or str(occurrence.get("schedule_id", "")) != schedule_id:
        raise HTTPException(status_code=404, detail="The requested schedule occurrence was not found.")
    if str(occurrence.get("task_id", "")):
        await require_task_access(request, str(occurrence["task_id"]))
    return occurrence


async def _occurrence_artifact_path(
    request: Request, runtime: ToolRuntime, schedule_id: str, occurrence_id: str, artifact_id: str,
):
    occurrence = await _authorize_occurrence(request, runtime, schedule_id, occurrence_id)
    task_id = str(occurrence.get("task_id", ""))
    if not task_id:
        raise HTTPException(status_code=404, detail="No downloaded artifact is available for this occurrence.")
    try:
        return await runtime.artifacts.resolve_registered_file(artifact_id, expected_task_id=task_id)
    except ArtifactAccessError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{schedule_id}/occurrences/{occurrence_id}/summary")
async def get_schedule_occurrence_summary(
    schedule_id: str,
    occurrence_id: str,
    request: Request,
) -> dict[str, object]:
    await _authorize_occurrence(request, _runtime(request), schedule_id, occurrence_id)
    summary = await build_schedule_occurrence_summary(_runtime(request), schedule_id, occurrence_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="The requested schedule occurrence was not found.")
    return summary.model_dump(mode="json", by_alias=True, exclude_none=True)


@router.post("/{schedule_id}/occurrences/{occurrence_id}/artifacts/{artifact_id}/open")
async def open_schedule_occurrence_artifact(
    schedule_id: str, occurrence_id: str, artifact_id: str, request: Request,
) -> dict[str, str]:
    _row, path = await _occurrence_artifact_path(
        request, _runtime(request), schedule_id, occurrence_id, artifact_id,
    )
    try:
        open_file_with_default(path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="The file could not be opened.") from exc
    return {"status": "opened"}


@router.post("/{schedule_id}/occurrences/{occurrence_id}/artifacts/{artifact_id}/reveal")
async def reveal_schedule_occurrence_artifact(
    schedule_id: str, occurrence_id: str, artifact_id: str, request: Request,
) -> dict[str, str]:
    _row, path = await _occurrence_artifact_path(
        request, _runtime(request), schedule_id, occurrence_id, artifact_id,
    )
    try:
        open_path_in_front(path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="The containing folder could not be opened.") from exc
    return {"status": "revealed"}
