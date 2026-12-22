from __future__ import annotations

import asyncio
from pathlib import Path

from Application.tool_runtime.client_directory import ClientDirectory
from Application.tool_runtime.contracts import ResolvedToolCall
from Application.tool_runtime.download_adapter import DownloadToolAdapter
from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.gst_login_tool import GstLoginToolHandlers
from Application.tool_runtime.notice_tool_handlers import NoticeToolHandlers
from Application.tool_runtime.principal_access import PrincipalAccess, load_principal_access
from Application.tool_runtime.return_tool_handlers import ReturnToolHandlers
from Application.tool_runtime.schedule_tool_handlers import ScheduleToolHandlers
from Application.tool_runtime.sqlite_store import ToolRuntimeStore
from Application.tool_runtime.task_handlers import TaskHandlers
from Application.tool_runtime.processing_tool_handlers import ProcessingToolHandlers
from Application.tool_runtime.processing_tool_sessions import ProcessingSessions


class ToolHandlers(
    ProcessingToolHandlers,
    GstLoginToolHandlers,
    ReturnToolHandlers,
    NoticeToolHandlers,
    TaskHandlers,
    ScheduleToolHandlers,
):
    def __init__(self, clients: ClientDirectory, store: ToolRuntimeStore, *, app_root: Path | None = None) -> None:
        self.clients = clients
        self.store = store
        self.app_root = Path(app_root) if app_root is not None else store.path.parent.parent
        self.downloads = DownloadToolAdapter(clients)
        self.schedule_service = None
        self.local_ai_service = None
        self.dispatcher = None
        self.artifact_registry = None
        self.processing_sessions = ProcessingSessions()

    def bind_schedule_service(self, service) -> None:
        self.schedule_service = service

    def bind_local_ai_service(self, service) -> None:
        self.local_ai_service = service

    def bind_dispatcher(self, dispatcher) -> None:
        self.dispatcher = dispatcher

    def bind_artifact_registry(self, artifact_registry) -> None:
        self.artifact_registry = artifact_registry

    def _schedules(self):
        if self.schedule_service is None:
            raise RuntimeError("Schedule service is unavailable.")
        return self.schedule_service

    async def execute(
        self,
        call: ResolvedToolCall,
        *,
        task_id: str,
        client_id: str = "",
        progress_callback=None,
        item_completed=None,
    ) -> HandlerResult:
        handler = getattr(self, call.handler_name, None)
        if handler is None:
            return HandlerResult("failed", "The tool adapter is not implemented.")
        kwargs = {
            "task_id": task_id,
            "client_id": client_id,
            "target": next(
                (target for target in call.targets if target.client_id == client_id),
                None,
            ),
        }
        if progress_callback is not None:
            kwargs["progress_callback"] = progress_callback
        if item_completed is not None:
            kwargs["item_completed"] = item_completed
        return await handler(call, **kwargs)

    async def _caller_access(self, kwargs) -> PrincipalAccess | None:
        """The human starter's current access; None for MCP and other machine callers."""
        task_id = str(kwargs.get("task_id", "") or "")
        record = await self.store.get_task(task_id) if task_id else None
        principal_id = record.principal_id if record is not None else ""
        return await asyncio.to_thread(load_principal_access, principal_id, self.clients)

    async def _granted(self, kwargs) -> frozenset[str] | None:
        access = await self._caller_access(kwargs)
        return None if access is None else access.granted

    async def search_clients(self, call, **_kwargs) -> HandlerResult:
        allowed = await self._granted(_kwargs)
        items = await self.clients.search(str(call.arguments.get("query", "")), allowed=allowed)
        return HandlerResult("succeeded", f"Found {len(items)} client(s).", {"clients": items})

    async def get_fulminate_status(self, _call, **_kwargs) -> HandlerResult:
        return HandlerResult("succeeded", "Fulminate desktop is available.", {"available": True})

    async def list_clients(self, _call, **_kwargs) -> HandlerResult:
        allowed = await self._granted(_kwargs)
        clients = [item for item in await self.clients.all() if allowed is None or item.client_id in allowed]
        return HandlerResult(
            "succeeded",
            f"Found {len(clients)} saved client(s).",
            {"clients": [self.clients.safe_view(client) for client in clients]},
        )

    async def get_client(self, call, **_kwargs) -> HandlerResult:
        client = await self.clients.by_id(str(call.arguments.get("client_id", "")))
        return HandlerResult("succeeded", result={"client": self.clients.safe_view(client)})

    async def get_client_segments(self, _call, **_kwargs) -> HandlerResult:
        segments = await self.clients.segment_summaries()
        return HandlerResult("succeeded", result={"segments": segments})

    async def get_segment_members(self, call, **_kwargs) -> HandlerResult:
        allowed = await self._granted(_kwargs)
        members = [
            item for item in await self.clients.segment_members(str(call.arguments.get("segment", "")))
            if allowed is None or item.client_id in allowed
        ]
        return HandlerResult(
            "succeeded",
            result={"clients": [self.clients.safe_view(client) for client in members]},
        )

    async def set_client_segments(self, call, **_kwargs) -> HandlerResult:
        client = await self.clients.set_segments(
            str(call.arguments.get("client_id", "")),
            call.arguments.get("segments", ()),
        )
        return HandlerResult("succeeded", "Client segments updated.", {"client": self.clients.safe_view(client)})
