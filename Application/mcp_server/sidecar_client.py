from __future__ import annotations

import hashlib
import uuid
from typing import Any

import anyio
import httpx

from Application.mcp_server.locator import RuntimeUnavailableError, read_runtime_locator


BRIDGE_API_VERSION = 2
HELLO_PATH = "/api/mcp/hello"
CALLS_PATH = "/api/mcp/calls"
ATTACHMENTS_PATH = "/api/mcp/purchase-reco/attachments"
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
_MAYBE_SENT_ERRORS = (
    httpx.ReadError, httpx.ReadTimeout, httpx.WriteError, httpx.WriteTimeout, httpx.RemoteProtocolError,
)


class BridgeConnectionError(RuntimeError):
    def __init__(self, code: str, message: str, next_step: str) -> None:
        super().__init__(message)
        self.code = code
        self.next_step = next_step


class SidecarResponseError(RuntimeError):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        super().__init__("Fulminate rejected the connector request.")
        self.status_code = status_code
        self.payload = payload


class FulminateMcpClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._hello_identity = ""

    @staticmethod
    def _identity(payload: dict[str, object]) -> str:
        raw = f"{payload['pid']}:{payload['created']}:{payload['bearer_token']}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _connection(payload: dict[str, object]) -> tuple[str, dict[str, str]]:
        return (
            str(payload["base_url"]).rstrip("/"),
            {"Authorization": f"Bearer {payload['bearer_token']}"},
        )

    @staticmethod
    def _check_hello(response: httpx.Response) -> None:
        if response.status_code >= 400:
            raise SidecarResponseError(response.status_code, _safe_json(response))
        try:
            version = int(_safe_json(response).get("bridge_api_version", -1))
        except (TypeError, ValueError, OverflowError):
            version = -1
        if version != BRIDGE_API_VERSION:
            raise BridgeConnectionError(
                "VERSION_MISMATCH",
                "The Fulminate connector and the running app use different bridge versions.",
                "Copy the MCP configuration from the running Fulminate app, then reconnect.",
            )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        timeout: float,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files=None,
    ) -> httpx.Response:
        is_call = path == CALLS_PATH
        is_attachment = path == ATTACHMENTS_PATH
        is_hello = path == HELLO_PATH
        can_refresh = method == "GET" or is_call
        submitted_to = ""
        outcome_unknown = False
        for attempt in range(2):
            request_started = False
            try:
                locator = await anyio.to_thread.run_sync(read_runtime_locator, abandon_on_cancel=True)
                base_url, headers = self._connection(locator)
                identity = self._identity(locator)
                if submitted_to and identity != submitted_to:
                    raise _call_outcome_unknown()
                async with httpx.AsyncClient(
                    timeout=timeout,
                    headers=headers,
                    transport=self._transport,
                    trust_env=False,
                ) as client:
                    if not is_hello and identity != self._hello_identity:
                        hello = await client.get(f"{base_url}{HELLO_PATH}")
                        if hello.status_code == 401 and can_refresh and attempt == 0:
                            self._hello_identity = ""
                            continue
                        self._check_hello(hello)
                        self._hello_identity = identity

                    request_started = True
                    if is_call:
                        submitted_to = identity
                    response = await client.request(
                        method,
                        f"{base_url}{path}",
                        json=json,
                        params=params,
                        files=files,
                    )
                if response.status_code == 401 and can_refresh and attempt == 0:
                    self._hello_identity = ""
                    continue
                if is_hello:
                    self._check_hello(response)
                    self._hello_identity = identity
                elif response.status_code >= 400:
                    raise SidecarResponseError(response.status_code, _safe_json(response))
                return response
            except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
                self._hello_identity = ""
                if request_started and isinstance(exc, _MAYBE_SENT_ERRORS):
                    if is_call:
                        outcome_unknown = True
                    elif method == "POST":
                        raise BridgeConnectionError(
                            "SUBMISSION_OUTCOME_UNKNOWN",
                            "The connection was lost after the request was sent.",
                            "Check task_status for this task before trying again.",
                        ) from None
                if attempt == 0 and not is_attachment and isinstance(exc, _NOT_SENT_ERRORS + _MAYBE_SENT_ERRORS):
                    continue
                if outcome_unknown:
                    raise _call_outcome_unknown() from None
                raise BridgeConnectionError(
                    "CONNECTION_FAILED",
                    "The connector could not reach Fulminate desktop.",
                    "Start Fulminate, then try again.",
                ) from None
            except (RuntimeUnavailableError, BridgeConnectionError, SidecarResponseError):
                if outcome_unknown:
                    raise _call_outcome_unknown() from None
                raise

        raise BridgeConnectionError(
            "CONNECTION_FAILED",
            "The connector could not authenticate with Fulminate desktop.",
            "Confirm Fulminate is open, then try again.",
        )

    async def _request_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return _safe_json(await self._request(method, path, **kwargs))

    async def check_status(self) -> None:
        await self._request("GET", HELLO_PATH, timeout=10)

    async def list_tools(self) -> list[dict[str, Any]]:
        payload = await self._request_json("GET", "/api/mcp/tools", timeout=10)
        return list(payload.get("tools", []))

    def set_client_label(self, value: str) -> None:
        self._client_label = str(value or "")

    async def call_tool(self, name: str, arguments: dict[str, Any], *, request_id: str | None = None) -> dict[str, Any]:
        if name == "task_status":
            task_id = str(arguments.get("task_id", ""))
            page = {key: arguments[key] for key in ("phase_id", "member_ref", "start", "limit") if key in arguments}
            payload = await self.get_task(task_id, **page)
            return dict(payload.get("task", {}))
        if name == "list_tasks":
            try:
                limit = int(arguments.get("limit", 12))
            except (TypeError, ValueError):
                raise SidecarResponseError(422, {
                    "status": "error", "code": "SCHEMA_VALIDATION", "message": "limit must be a whole number from 1 to 12.",
                    "next_step": "Retry list_tasks with a numeric limit, or omit it.",
                }) from None
            return await self.list_tasks(
                limit=limit, cursor=str(arguments.get("cursor", ""))
            )
        return await self._request_json(
            "POST",
            CALLS_PATH,
            timeout=30,
            json={
                "tool_name": name,
                "request_id": request_id or f"mcp_{uuid.uuid4().hex}",
                "arguments": arguments,
                "client_label": str(getattr(self, "_client_label", "") or ""),
            },
        )

    async def attach_purchase_inputs(self, task_id: str, question_id: str, files) -> dict[str, Any]:
        return await self._request_json(
            "POST", ATTACHMENTS_PATH, timeout=120,
            params={"task_id": task_id, "question_id": question_id}, files=files,
        )

    async def get_task(self, task_id: str, **page: Any) -> dict[str, Any]:
        return await self._request_json("GET", f"/api/mcp/tasks/{task_id}", timeout=10, **({"params": page} if page else {}))

    async def list_tasks(self, *, limit: int = 12, cursor: str = "") -> dict[str, Any]:
        return await self._request_json(
            "GET", "/api/mcp/tasks", timeout=10, params={"limit": max(1, min(limit, 12)), "cursor": cursor}
        )

    async def update_task(self, task_id: str, input_responses: dict[str, Any]) -> dict[str, Any]:
        return await self._request_json(
            "POST", f"/api/mcp/tasks/{task_id}/input", timeout=30,
            json={"input_responses": input_responses},
        )

    async def cancel_task(self, task_id: str) -> dict[str, Any]:
        return await self._request_json(
            "POST", f"/api/mcp/tasks/{task_id}/cancel", timeout=30
        )

    async def read_artifact(self, artifact_id: str) -> tuple[bytes, str]:
        response = await self._request("GET", f"/api/mcp/artifacts/{artifact_id}", timeout=30)
        return response.content, str(response.headers.get("content-type", "application/octet-stream"))


def _call_outcome_unknown() -> BridgeConnectionError:
    return BridgeConnectionError(
        "SUBMISSION_OUTCOME_UNKNOWN",
        "The request may have reached Fulminate, but its outcome could not be confirmed.",
        "Check recent tasks before starting the operation again.",
    )


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return dict(payload) if isinstance(payload, dict) else {}
