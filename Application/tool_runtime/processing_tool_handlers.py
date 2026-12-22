"""Connect the Tool Runtime to app-owned processing jobs."""
import asyncio

from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.permission_store import MCP_POLICY_KEY
from Application.tool_runtime.processing_tool_sessions import ProcessingSessions


PROCESSING_START_TOOLS = frozenset({"reconciliation", "consolidation"})
PROCESSING_TOOLS = PROCESSING_START_TOOLS


class ProcessingToolHandlers:
    async def consolidation(self, call, *, task_id, client_id, target, **_):
        from Application.business_workflows.books_reco_workflow import load_reco_settings
        from Application.processing.clients.folders import resolve_existing_folder_for_gstin
        from Application.sidecar.client_access import validate_folder_path
        from Application.sidecar.processing_tool_job import ProcessingInputError, ProcessingToolJob
        from Application.sidecar.reco_coordination import reco_job_manager

        record = await self.store.get_task(task_id)
        root = self.artifact_registry.download_root
        try:
            client = await self.clients.by_id(client_id)
            if not record or not target.identifier_value or client.gstin != target.identifier_value:
                raise ValueError()
            folder = await asyncio.to_thread(resolve_existing_folder_for_gstin, root, client.gstin)
            if not folder:
                raise ValueError()
            validate_folder_path(root, folder)
            owner, _ = await reco_job_manager._resolve_client_identity(folder)
            if owner != client_id:
                raise ValueError()
        except Exception:
            return HandlerResult("failed", "Choose a saved GST client with an existing returns folder.")

        settings = await asyncio.to_thread(load_reco_settings, self.app_root)
        job = ProcessingToolJob(task_id, root, folder, call, settings, self.store, self.artifact_registry)
        self.processing_sessions.add(record, client_id, job)
        try:
            await job.run()
        except asyncio.CancelledError:
            job.status, job.message, job.questions = "cancelled", "Processing cancelled.", {}
            raise
        except Exception as exc:
            message = str(exc) if isinstance(exc, ProcessingInputError) else "Processing could not finish. Check the inputs in Fulminate."
            job.status, job.message, job.questions = "failed", message, {}
            return HandlerResult("failed", job.message, job.snapshot())
        return HandlerResult("cancelled" if job.status == "cancelled" else
                             "completed_with_issues" if job.output.get("warnings") else "succeeded",
                             job.message, job.snapshot())

    reconciliation = consolidation

    async def owned_processing(self, record, operation_id, client_id):
        job = self.processing_sessions.owned(record, operation_id, client_id)
        permissions = await self.store.tool_permissions(MCP_POLICY_KEY)
        client = await self.clients.by_id(client_id)
        if (effective_mcp_permission(job.call.tool_name, permissions.get(job.call.tool_name)) == "off"
                or client.gstin != job.call.targets[0].identifier_value):
            raise LookupError("This processing operation is unavailable.")
        return job

    async def processing_job_for_task(self, record):
        targets = await self.store.list_task_targets(record.task_id)
        if len(targets) != 1:
            raise LookupError("Processing task is unavailable.")
        return await self.owned_processing(record, record.task_id, targets[0]["client_id"])

    async def processing_review_page(self, record, *, phase_id, member_ref, start, limit):
        from Application.sidecar.reco_operations import read_reconciliation_review

        job = await self.processing_job_for_task(record)
        if job.status != "input_required" or not job.review.get("review_session_id"):
            raise LookupError("Review is unavailable.")
        manifests = {item["phase_id"]: item for item in job.review.get("review_phases", [])}
        scope = manifests["grouping" if member_ref else phase_id]["scope"]
        page = await asyncio.to_thread(
            read_reconciliation_review, job.review["review_session_id"],
            phase_id="" if member_ref else phase_id, member_ref=member_ref, scope=scope, start=start, limit=limit,
        )
        return job.public_review_page(page)

    async def respond_processing(self, record, question_id, response):
        from Application.business_workflows.purchase_reco_input import correct_register_mapping
        from Application.tool_runtime.processing_tool_schemas import ProcessingResponse

        job = await self.processing_job_for_task(record)
        if job.last_response == (question_id, response):
            return
        if not question_id or question_id != job.question_id:
            raise ValueError("This question is no longer current. Use task_status to get the current question.")
        command = ProcessingResponse.model_validate(response).model_dump(exclude_none=True)
        if command["action"] == "set_columns" and "purchase_mapping" in job.questions:
            if not ({"sheet_name", "header_row", "data_start_row", "column_mapping"} & command.keys()):
                raise ValueError("Supply column_mapping, data_start_row, header_row, or sheet_name with set_columns.")
            try:
                command["inspection"] = await asyncio.to_thread(
                    correct_register_mapping, job.workbook, job.output["mapping"], command,
                )
            except OSError:
                raise ValueError("The selected purchase register could not be read.") from None
            if job.last_response == (question_id, response):
                return
            if question_id != job.question_id:
                raise ValueError("This question is no longer current. Use task_status to get the current question.")
        job.submit(command)
        job.last_response = (question_id, response)
