from __future__ import annotations

from Application.storage_paths import processing_temp

import asyncio
import hashlib
import secrets
import shutil
from Application.storage_cleanup import remove_tree
from datetime import datetime, timezone
from pathlib import Path

from Application.processing.clients.folders import resolve_existing_folder_for_gstin
from Application.tool_runtime.artifact_store import ArtifactStore
from Application.tool_runtime.artifact_validation import existing_artifact_is_valid
from Application.tool_runtime.client_directory import ClientResolutionError
from Application.tool_runtime.contracts import ResolvedToolTarget
from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.permission_store import MCP_POLICY_KEY
from Application.tool_runtime.public_contracts import ApprovalReviewV1, ArtifactDescriptorV1

ARTIFACT_COLUMNS = {
    "gstr1_zip": "GSTR1_zip", "gstr1_pdf": "GSTR1_pdf",
    "gstr2a_json": "GSTR2A_json", "gstr2b_json": "GSTR2B_json",
    "gstr2b_excel": "GSTR2B_excel", "gstr3b_json": "GSTR3B_json",
    "gstr3b_pdf": "GSTR3B_pdf", "gstr3b_sysgen_pdf": "GSTR3B_sysgen_pdf",
    "ecl": "ECL", "ecrl": "ECRL", "ecrr": "ECRR",
}
MIME_BY_SUFFIX = {
    ".json": "application/json", ".zip": "application/zip",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
}
RAW_ARTIFACT_BYTE_LIMIT = 12 * 1024 * 1024


class ArtifactAccessError(ValueError):
    def __init__(self, code: str, message: str, next_step: str) -> None:
        super().__init__(message)
        self.code = code
        self.next_step = next_step


class ToolArtifactRegistry:
    """Registers exact managed files; public callers never provide paths."""

    def __init__(self, runtime_store, clients, download_root: Path, *, app_root: Path) -> None:
        self.store = ArtifactStore(runtime_store)
        self.runtime_store = runtime_store
        self.clients = clients
        self.app_root = Path(app_root).resolve()
        self.download_root = Path(download_root).resolve()
        self.export_root = processing_temp("mcp_artifacts", self.app_root)
        self._export_session_root: Path | None = None
        self._session_artifact_ids: set[str] = set()

    async def initialize(self) -> None:
        self._export_session_root = await asyncio.to_thread(
            _create_export_session, self.export_root
        )

    async def close(self) -> None:
        await asyncio.to_thread(_remove_export_session, self._export_session_root)
        self._export_session_root = None

    async def _candidate_paths(
        self, target: ResolvedToolTarget, period: str, artifact_type: str
    ) -> tuple[Path, ...]:
        if target.portal_type != "GST" or not target.identifier_value:
            return ()
        folder = resolve_existing_folder_for_gstin(self.download_root, target.identifier_value)
        if not folder:
            return ()
        column = ARTIFACT_COLUMNS.get(artifact_type, "")
        if not column:
            return ()
        kind, _, file_format = column.partition("_")
        sysgen = file_format == "sysgen_pdf"
        if sysgen:
            file_format = "pdf"
        from Application.processing.source_files.select_files import select_files
        selected = await asyncio.to_thread(
            select_files, self.download_root, folder, [period], kind,
            file_format or "csv", sysgen_only=sysgen, register=False,
        )
        return tuple(selected.files.get(period, ()))

    @staticmethod
    def _preferred_path(paths: list[Path]) -> Path:
        return sorted(paths, key=lambda path: (-path.stat().st_mtime_ns, str(path).lower()))[0]

    async def is_available(self, target: ResolvedToolTarget, period: str, artifact_type: str) -> bool:
        return bool(await self._candidate_paths(target, period, artifact_type))

    async def register_data_item(
        self, *, task_id: str, target: ResolvedToolTarget, period: str,
        artifact_type: str, byte_limit: int,
    ) -> tuple[str, tuple[dict[str, object], ...], int]:
        paths = await self._candidate_paths(target, period, artifact_type)
        if not paths:
            return "missing", (), 0
        sizes = [path.stat().st_size for path in paths]
        oversized = [size for size in sizes if size > byte_limit]
        if oversized:
            return "too_large", (), max(oversized)
        payloads: list[dict[str, object]] = []
        for path, size in zip(paths, sizes):
            try:
                relative = path.relative_to(self.download_root)
            except ValueError:
                return "missing", (), 0
            payloads.append(self._payload(task_id, target, period, artifact_type, path, size, relative))
        artifact_ids = await self.store.register_many(tuple(payloads))
        self._session_artifact_ids.update(artifact_ids)
        return "available", tuple(
            {
                "artifact_id": artifact_id,
                "artifact_type": artifact_type,
                "period": period,
                "resource_uri": f"fulminate://artifacts/{artifact_id}",
            }
            for artifact_id in artifact_ids
        ), 0

    def _payload(
        self, task_id: str, target: ResolvedToolTarget, period: str,
        artifact_type: str, path: Path, size: int, relative: Path,
    ) -> dict[str, object]:
        return {
            "task_id": task_id, "client_id": target.client_id,
            "artifact_type": artifact_type, "period": period,
            "display_name": path.name,
            "mime_type": MIME_BY_SUFFIX.get(path.suffix.lower(), "application/octet-stream"),
            "byte_size": size, "sha256": _sha256(path),
            "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "managed_relative_path": relative.as_posix(),
        }

    async def register_item(
        self, *, task_id: str, target: ResolvedToolTarget, period: str, artifact_type: str
    ) -> int:
        paths = await self._candidate_paths(target, period, artifact_type)
        payloads: list[dict[str, object]] = []
        for path in paths:
            try:
                relative = path.relative_to(self.download_root)
            except ValueError:
                continue
            payloads.append(self._payload(task_id, target, period, artifact_type, path, path.stat().st_size, relative))
        return len(await self.store.register_many(tuple(payloads))) if payloads else 0

    async def register_processing_output(self, task_id, target, period, folder, artifact_type, path):
        task = await self.runtime_store.get_task(task_id)
        if task is None or task.source != "mcp":
            raise ValueError("Only MCP tasks can register processing workbooks.")

        def inspect():
            resolved = path.resolve(strict=True)
            client_root = self.download_root / folder
            relative = resolved.relative_to(client_root)
            if (path.absolute() != resolved or len(relative.parts) < 2
                    or relative.parts[0] != ("Recos" if artifact_type in {"purchase_reco", "annual_8a_reco"} else "Consos")
                    or resolved.suffix.lower() != ".xlsx" or not resolved.is_file()):
                raise ValueError("The generated workbook is outside the client output folders.")
            payload = self._payload(task_id, target, period, artifact_type, resolved,
                                    resolved.stat().st_size, resolved.relative_to(self.download_root))
            payload["display_name"] = {"purchase_reco": "Purchase Reconciliation.xlsx", "annual_8a_reco": "GSTR 8A vs 2B Reconciliation.xlsx"}.get(artifact_type, "Return Consolidation.xlsx")
            return payload

        artifact_id = await self.store.register(await asyncio.to_thread(inspect))
        self._session_artifact_ids.add(artifact_id)
        try:
            await self.authorize_mcp_artifact(artifact_id, task.principal_id)
            await self.export_mcp_paths(task_id)
        except (ArtifactAccessError, OSError) as exc:
            self._session_artifact_ids.discard(artifact_id)
            return {"type": artifact_type, "delivery_error": (
                str(exc) if isinstance(exc, ArtifactAccessError) else "Could not stage the workbook for MCP."
            )}
        return {"uri": f"fulminate://artifacts/{artifact_id}", "type": artifact_type}

    async def authorize_mcp_artifact(self, artifact_id: str, principal_id: str) -> None:
        row = await self.store.get(artifact_id)
        task = await self.runtime_store.get_task(str(row["task_id"])) if row else None
        is_processing = row and row["artifact_type"] in {"purchase_reco", "annual_8a_reco", "return_consolidation"}
        if (task is not None and task.source == "mcp" and task.principal_id == principal_id
                and principal_id != MCP_POLICY_KEY):
            if not is_processing:
                return
            tool_name = task.tool_ref.rsplit("@", 1)[0]
            permissions = await self.runtime_store.tool_permissions(MCP_POLICY_KEY)
            if effective_mcp_permission(tool_name, permissions.get(tool_name)) != "off":
                targets = await self.runtime_store.list_task_targets(task.task_id)
                try:
                    client = await self.clients.by_id(str(row["client_id"]))
                except ClientResolutionError:
                    client = None
                relative = Path(str(row["managed_relative_path"]))
                from Application.processing.clients.folders import extract_gstin_from_folder
                if (client and len(relative.parts) >= 2 and
                        any(item["client_id"] == client.client_id for item in targets) and
                        extract_gstin_from_folder(relative.parts[0]) == client.gstin):
                    return
        if is_processing:
            raise ArtifactAccessError("ARTIFACT_NOT_FOUND", "The workbook is unavailable.", "Check the original processing task.")
        raise ArtifactAccessError("ARTIFACT_NOT_FOUND", "The requested artifact was not found.", "Request a new approved data read.")

    async def descriptors(self, task_id: str, review: ApprovalReviewV1 | None) -> tuple[ArtifactDescriptorV1, ...]:
        if review is None:
            return ()
        targets = {target.client_id: target for target in review.targets}
        descriptors: list[ArtifactDescriptorV1] = []
        for row in await self.store.list_for_run(task_id):
            target = targets.get(str(row["client_id"]))
            if target is None or not target.portal_type or not target.identifier_type:
                continue
            artifact_id = str(row["artifact_id"])
            descriptors.append(ArtifactDescriptorV1(
                artifact_id=artifact_id, display_name=str(row["display_name"]),
                artifact_type=str(row["artifact_type"]), period=str(row["period"]),
                client_id=target.client_id, client_name=target.client_name,
                portal_type=target.portal_type, identifier_type=target.identifier_type,
                identifier_value=target.identifier_value, mime_type=str(row["mime_type"]),
                byte_size=int(row["byte_size"]), sha256=str(row["sha256"]),
                modified_at=str(row["modified_at"]), resource_uri=f"fulminate://artifacts/{artifact_id}",
            ))
        return tuple(descriptors)

    async def resource_links(self, task_id: str) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "name": str(row["display_name"]),
                "uri": f"fulminate://artifacts/{row['artifact_id']}",
                "mime_type": str(row["mime_type"]),
                "byte_size": int(row["byte_size"]),
            }
            for row in await self.store.list_for_run(task_id)
            if str(row["artifact_id"]) in self._session_artifact_ids
        )

    async def has_session_artifacts(self, task_id: str) -> bool:
        return any(
            str(row["artifact_id"]) in self._session_artifact_ids
            for row in await self.store.list_for_run(task_id)
        )

    async def export_mcp_paths(self, task_id: str) -> dict[str, str]:
        """Stage validated MCP artifacts once in the private export session."""
        if self._export_session_root is None:
            raise ArtifactAccessError(
                "ARTIFACT_UNAVAILABLE",
                "The approved artifact session is unavailable.",
                "Restart Fulminate and request the data again.",
            )
        paths: dict[str, str] = {}
        for item in await self.store.list_for_run(task_id):
            artifact_id = str(item["artifact_id"])
            if artifact_id not in self._session_artifact_ids:
                continue
            filename = str(item["display_name"])
            destination = self._export_session_root / artifact_id / Path(filename).name
            if destination.is_file():
                await asyncio.to_thread(_read_session_export, destination, item, RAW_ARTIFACT_BYTE_LIMIT)
                paths[artifact_id] = str(destination)
                continue
            content, _row, filename = await self.read_artifact(
                artifact_id, byte_limit=RAW_ARTIFACT_BYTE_LIMIT, expected_source="mcp"
            )
            exported = await asyncio.to_thread(
                _write_session_export,
                self._export_session_root,
                artifact_id,
                filename,
                content,
            )
            paths[artifact_id] = str(exported)
        return paths

    async def read_artifact(
        self, artifact_id: str, *, byte_limit: int, expected_source: str
    ) -> tuple[bytes, dict[str, object], str]:
        if not artifact_id.startswith("artifact_") or len(artifact_id) != 41:
            raise ArtifactAccessError("ARTIFACT_NOT_FOUND", "The requested artifact was not found.", "Request a new approved data read.")
        row = await self.store.get(artifact_id)
        run = await self.runtime_store.get_task(str(row["task_id"])) if row else None
        if row is None or run is None or run.source != expected_source:
            raise ArtifactAccessError("ARTIFACT_NOT_FOUND", "The requested artifact was not found.", "Request a new approved data read.")
        if str(run.tool_ref).startswith("list_returns@") and artifact_id not in self._session_artifact_ids:
            raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The approved data link expired when Fulminate restarted.", "Request the data again and approve it in Fulminate.")
        relative = Path(str(row["managed_relative_path"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The artifact is outside Fulminate's managed downloads.", "Request the data again.")
        path = (self.download_root / relative).resolve()
        if not path.is_relative_to(self.download_root):
            raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The artifact is outside Fulminate's managed downloads.", "Request the data again.")
        try:
            if not path.is_file():
                raise FileNotFoundError
            data = await asyncio.to_thread(_read_limited, path, byte_limit)
        except OSError as exc:
            raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The downloaded artifact is no longer available.", "Request the data again.") from exc
        if data is None:
            raise ArtifactAccessError("ARTIFACT_TOO_LARGE", "The artifact is too large for this resource read.", "Request a smaller supported artifact.")
        sibling_rows = [
            item for item in await self.store.list_for_run(str(row["task_id"]))
            if item["client_id"] == row["client_id"] and item["artifact_type"] == row["artifact_type"] and item["period"] == row["period"]
        ]
        sibling_paths = [str((self.download_root / Path(str(item["managed_relative_path"]))).resolve()) for item in sibling_rows]
        client_root = self.download_root / relative.parts[0]
        if (
            len(data) != int(row["byte_size"])
            or MIME_BY_SUFFIX.get(path.suffix.lower()) != row["mime_type"]
            or not existing_artifact_is_valid(str(row["artifact_type"]), str(row["period"]), sibling_paths, client_root=client_root)
            or hashlib.sha256(data).hexdigest() != row["sha256"]
        ):
            raise ArtifactAccessError("ARTIFACT_CHANGED", "The downloaded artifact changed after registration.", "Request the data again.")
        return data, row, str(row["display_name"])

    async def read_mcp_artifact(self, artifact_id: str, *, byte_limit: int) -> tuple[bytes, dict[str, object], str]:
        row = await self.store.get(artifact_id)
        if row and row["artifact_type"] in {"purchase_reco", "annual_8a_reco", "return_consolidation"}:
            if artifact_id not in self._session_artifact_ids or self._export_session_root is None:
                raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The workbook link has expired.", "Open the saved workbook in Fulminate.")
            name = str(row["display_name"])
            path = self._export_session_root / artifact_id / Path(name).name
            data = await asyncio.to_thread(_read_session_export, path, row, byte_limit)
            return data, row, name
        return await self.read_artifact(
            artifact_id, byte_limit=byte_limit, expected_source="mcp"
        )

    async def resolve_registered_file(
        self, artifact_id: str, *, expected_task_id: str
    ) -> tuple[dict[str, object], Path]:
        """Resolve one managed artifact without disclosing its path to a caller."""
        if not artifact_id.startswith("artifact_") or len(artifact_id) != 41:
            raise ArtifactAccessError(
                "ARTIFACT_NOT_FOUND", "The requested artifact was not found.", "Refresh the run details."
            )
        row = await self.store.get(artifact_id)
        if row is None or str(row["task_id"]) != expected_task_id:
            raise ArtifactAccessError(
                "ARTIFACT_NOT_FOUND", "The requested artifact was not found.", "Refresh the run details."
            )
        relative = Path(str(row["managed_relative_path"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise ArtifactAccessError(
                "ARTIFACT_UNAVAILABLE", "The artifact is outside Fulminate's managed downloads.", "Refresh the run details."
            )
        path = (self.download_root / relative).resolve()
        try:
            path.relative_to(self.download_root)
        except ValueError as exc:
            raise ArtifactAccessError(
                "ARTIFACT_UNAVAILABLE", "The artifact is outside Fulminate's managed downloads.", "Refresh the run details."
            ) from exc
        if not path.is_file():
            raise ArtifactAccessError(
                "ARTIFACT_UNAVAILABLE", "The downloaded artifact is no longer available.", "Refresh the run details."
            )
        return row, path


def _read_limited(path: Path, byte_limit: int) -> bytes | None:
    with path.open("rb") as stream:
        data = stream.read(byte_limit + 1)
    return None if len(data) > byte_limit else data


def _create_export_session(export_root: Path) -> Path:
    export_root.mkdir(parents=True, exist_ok=True)
    for child in export_root.iterdir():
        if not child.is_dir() or not child.name.startswith("session_"):
            continue
        _remove_export_session(child)
    session_root = export_root / f"session_{secrets.token_hex(16)}"
    session_root.mkdir()
    return session_root


def _remove_export_session(session_root: Path | None) -> None:
    if session_root is not None and session_root.is_dir():
        try:
            remove_tree(session_root, boundary=session_root.parent)
        except OSError:
            # A prior Claude/Explorer file handle must not block a new sidecar session.
            pass


def _write_session_export(
    session_root: Path, artifact_id: str, filename: str, content: bytes
) -> Path:
    destination = session_root / artifact_id / Path(filename).name
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{secrets.token_hex(16)}.tmp")
    try:
        temporary.write_bytes(content)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _read_session_export(path: Path, row: dict[str, object], byte_limit: int) -> bytes:
    next_step = "Request the data again or open the original in Fulminate."
    try:
        if path.resolve(strict=True) != path:
            raise OSError("Unexpected artifact location")
        data = _read_limited(path, byte_limit)
    except OSError as exc:
        raise ArtifactAccessError("ARTIFACT_UNAVAILABLE", "The staged file is unavailable.", next_step) from exc
    if data is None:
        raise ArtifactAccessError("ARTIFACT_TOO_LARGE", "The file exceeds the MCP read limit.", next_step)
    if len(data) != int(row["byte_size"]) or hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ArtifactAccessError("ARTIFACT_CHANGED", "The staged file could not be verified.", next_step)
    return data


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
