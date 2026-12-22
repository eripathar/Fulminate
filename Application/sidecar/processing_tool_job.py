"""Run processing tools on the same job objects used by Fulminate."""
import asyncio
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from Application.business_records.public_projection import public_business_value
from Application.business_workflows.processing_review_workflow import apply_purchase_answers
from Application.business_workflows.purchase_reco_input import build_purchase_request, inspect_register
from Application.tool_runtime.contracts import thaw
from Application.tool_runtime.redaction import redact_runtime_value


class ProcessingInputError(ValueError):
    """A processing error with a fixed, safe message for the caller."""


def public_values(value):
    return redact_runtime_value(public_business_value(value))


class ProcessingToolJob:
    def __init__(self, task_id, root, folder, call, settings, store, artifacts):
        self.task_id = task_id
        self.root = root
        self.folder = folder
        self.call = call
        self.settings = settings
        self.store = store
        self.artifacts = artifacts
        self.reco = call.tool_name == "reconciliation"
        self.annual_8a = self.reco and call.arguments.get("kind") == "annual_8a_2b"
        self.command = None
        self.wake = asyncio.Event()
        self.status = "working"
        self.message = "Starting processing."
        self.questions = {}
        self.question_id = ""
        self.last_response = None
        self.output = {}
        self.workbook = None
        self.two_b_paths = ()
        self.input_directory = None
        self.reco_request = None
        self.review = {}
        self.answers = {}
        self.group_keys = {}
        self.supplier_pairs = {}
        self.job_id = ""

    def snapshot(self):
        payload = public_values({
            "operation_id": self.task_id, "status": self.status, "message": self.message,
            "questions": self.questions, "question_id": self.question_id if self.questions else "",
            **{key: value for key, value in self.output.items() if key != "workbook"},
        })
        if "workbook" in self.output:
            payload["workbook"] = self.output["workbook"]
        return payload

    def public_review_page(self, page):
        if page.get("phase_id") == "grouping":
            for row in page["rows"]:
                key = str(row.get("group_key") or row["row_key"])
                reference = sha256(key.encode()).hexdigest()
                self.group_keys[reference] = key
                row["group_key"] = row["row_key"] = reference
        if page.get("phase_id") == "supplier_gstin_mapping":
            for row in page["rows"]:
                key = str(row["books_supplier_key"])
                for candidate in row["candidates"]:
                    identifier = candidate.pop("gstin")
                    reference = sha256(f"{self.task_id}:{key}:{identifier}".encode()).hexdigest()
                    self.supplier_pairs[(key, reference)] = identifier
                    candidate["candidate_ref"] = reference
        return public_values(page)

    def _engine_answers(self, answers):
        from copy import deepcopy
        answers = deepcopy(answers)
        supplier = answers.get("supplier_gstin_mapping", {}).get("values", {})
        if "supplier_gstin_mapping_approvals" in supplier:
            supplier["supplier_gstin_mapping_approvals"] = {
                key: self.supplier_pairs[(key, reference)]
                for key, reference in supplier["supplier_gstin_mapping_approvals"].items()
            }
        grouping = answers.get("grouping", {}).get("values", {})
        for field in ("split_selected_group_keys",):
            if field in grouping:
                grouping[field] = [self.group_keys[key] for key in grouping[field]]
        if "split_date_selections" in grouping:
            grouping["split_date_selections"] = {
                self.group_keys[key]: value for key, value in grouping["split_date_selections"].items()
            }
        if "grouping_selection" in grouping:
            for field in ("include", "exclude"):
                if field in grouping["grouping_selection"]:
                    grouping["grouping_selection"][field] = [self.group_keys[key] for key in grouping["grouping_selection"][field]]
        return answers

    async def set_state(self, status, message, questions=None):
        self.status, self.message = status, message
        self.questions = questions or {}
        if status in {"working", "input_required"}:
            await self.store.update_task(self.task_id, status=status, status_message=message,
                                         result=self.snapshot())

    async def wait(self, message, questions):
        self.question_id = uuid4().hex
        for key, response in (("purchase_mapping", {"action": "set_columns"}),
                              ("annual_8a_parts", {"action": "use_selected", "selected_files": []})):
            if key in questions:
                questions[key]["reply"] = {
                    "tool": "manage_task",
                    "arguments": {"task_id": self.task_id, "action": "respond", "question_id": self.question_id,
                                  "response": response},
                }
        await self.set_state("input_required", message, questions)
        try:
            await asyncio.wait_for(self.wake.wait(), timeout=7200)
        except TimeoutError:
            raise ProcessingInputError("The processing request expired. Start a new request.") from None
        self.wake.clear()
        command, self.command = self.command, None
        await self.set_state("working", "Continuing processing.")
        return command

    def submit(self, arguments):
        if self.status != "input_required" or self.command is not None:
            raise ValueError("This operation is not waiting for an answer.")
        action = arguments["action"]
        if action == "file":
            allowed = "purchase_register" in self.questions or "annual_8a_files" in self.questions
        elif action == "use_selected":
            from Application.sidecar.processing_tool_8a import check_selection

            allowed = check_selection(self.questions.get("annual_8a_parts"), arguments.get("selected_files"))
        elif self.reco:
            allowed = (action in self.questions.get("purchase_mapping", {}).get("choices", ())
                       or action in {"answer", "run"} and self.reco_request is not None
                       or action == "recheck_returns" and "missing_periods" in self.questions)
        else:
            allowed = action == "continue" and arguments.get("conso_action") in self.questions.get("conso", {}).get("choices", ())
        if not allowed:
            raise ValueError("Choose an action from the current processing question.")
        if action in {"answer", "run"}:
            submitted = {**self.answers, **thaw(arguments.get("answers", {}))}
            try:
                state, pending = apply_purchase_answers(self.review, self._engine_answers(submitted))
            except (AttributeError, KeyError, TypeError):
                raise ValueError("Use the fields and record references provided for the current review.") from None
            if action == "run" and pending:
                raise ValueError("Answer the remaining reconciliation questions before running.")
            arguments = {**arguments, "review_answers": submitted, "review_state": state}
        self.command = arguments
        self.wake.set()

    def attach_purchase_files(self, workbook, directory, two_b_paths=(), *, reco_request=None, tally_summary=""):
        # No await between the existing question claim and publication of its files.
        self.submit({"action": "file"})
        self.workbook, self.input_directory, self.two_b_paths = workbook, directory, tuple(two_b_paths)
        self.reco_request = reco_request
        if tally_summary:
            self.output["tally_summary"] = tally_summary

    async def run(self):
        try:
            if self.annual_8a:
                from Application.sidecar.processing_tool_8a import run_annual_8a

                await run_annual_8a(self)
            elif self.reco:
                await self.run_reco()
            else:
                await self.run_conso()
        finally:
            self.reco_request = self.workbook = self.command = None
            self.two_b_paths = ()
            self.review.clear()
            self.answers.clear()
            self.group_keys.clear()
            self.supplier_pairs.clear()
            if self.input_directory is not None:
                from Application.storage_cleanup import remove_tree
                await asyncio.to_thread(remove_tree, self.input_directory, boundary=self.input_directory.parent,
                                        ignore_errors=True)

    async def run_reco(self):
        from Application.processing.reco.purchase_2b.register_mapping import PURCHASE_MAPPING_COLUMNS

        source = self.call.arguments.get("register_source", "picker")
        message = ("Attach the purchase register with the Fulminate CLI." if source == "attachment"
                   else "Select the purchase register in Fulminate.")
        await self.wait(message, {
            "purchase_register": {"question": message, "source": source},
        })
        if self.reco_request is None:
            try:
                inspection = await asyncio.to_thread(inspect_register, self.workbook)
            except Exception:
                raise ProcessingInputError("The register could not be read. Check the file and start a new request.") from None
        mapping_message = "Check the fields that Fulminate could not map."
        while self.reco_request is None:
            if inspection["import_mode"] in {"normal", "legacy"} and not inspection.get("requires_mapping_review"):
                try:
                    self.reco_request = await asyncio.to_thread(
                        build_purchase_request, self.root, self.folder, self.call.periods,
                        self.workbook, inspection, self.settings, gstr2b_paths=self.two_b_paths,
                    )
                    break
                except (ValueError, OSError):
                    mapping_message = "The mapped register could not be prepared. Check the sheet, header and columns."
            self.output = {"mapping": {key: inspection[key] for key in (
                "sheet_name", "sheet_names", "header_row", "data_start_row", "source_columns", "column_mapping",
                "import_mode", "missing_normal_fields", "column_samples", "mapping_conflicts",
                "competing_header_rows", "competing_sheets", "duplicate_headers",
            ) if key in inspection}}
            command = await self.wait("Confirm the suggested worksheet, header, and columns."
                                      if inspection.get("requires_mapping_review") else mapping_message, {
                "purchase_mapping": {"choices": ["set_columns", "use_available_columns"]
                                     if inspection["import_mode"] == "minimal" and not inspection.get("requires_mapping_review")
                                     else ["set_columns"],
                                     "accepted_fields": list(PURCHASE_MAPPING_COLUMNS),
                                     "instruction": "Use the reply template. Supply changed 1-based column numbers in column_mapping or set data_start_row to the first transaction row. Ask before choosing use_available_columns."},
            })
            mapping_message = "Confirm the purchase register mapping."
            try:
                if command["action"] == "set_columns":
                    inspection = command["inspection"]
                else:
                    self.reco_request = await asyncio.to_thread(
                        build_purchase_request, self.root, self.folder, self.call.periods,
                        self.workbook, inspection, self.settings, gstr2b_paths=self.two_b_paths,
                    )
            except (ValueError, OSError):
                mapping_message = "Check the worksheet, header row and required columns."
        self.output.pop("mapping", None)
        await self.review_and_run("purchase_reco")

    async def review_and_run(self, artifact_type):
        """Prepare, answer review questions and run the current reco request."""
        from Application.sidecar.reco_operations import reconciliation_status, start_reconciliation
        from Application.processing.reco.common.review_snapshot import review_request_fingerprint

        needs_preparation = True
        while True:
            if needs_preparation:
                fingerprint = await asyncio.to_thread(review_request_fingerprint, self.reco_request)
                prepared = await self.reco_worker(self.reco_request, "prepare", start_reconciliation, reconciliation_status)
                envelope = prepared.data or {}
                if prepared.status not in {"done", "awaiting_input"} or envelope.get("status") not in {"success", "awaiting_input"}:
                    raise ProcessingInputError(
                        "GSTR 8A vs 2B could not be prepared. Check the Table 8A files and saved GSTR-2B files."
                        if self.annual_8a else
                        "Purchase review could not be prepared. Check the purchase register and saved GSTR-2B files.")
                self.review = (envelope.get("data") or {}).get("review_state") or {}
                self.answers.clear()
                self.group_keys.clear()
                self.supplier_pairs.clear()
                needs_preparation = False
            _, pending = apply_purchase_answers(self.review, self._engine_answers(self.answers))
            command = await self.wait("Answer the outstanding reconciliation questions." if self.annual_8a
                                      else "Answer the outstanding Purchase Reco questions.",
                                      pending or {"run": {"choices": ["run"]}})
            if command["action"] == "recheck_returns":
                needs_preparation = True
                continue
            self.answers = command["review_answers"]
            if command["action"] == "run":
                state = command["review_state"]
                break
        if await asyncio.to_thread(review_request_fingerprint, self.reco_request) != fingerprint:
            raise ProcessingInputError("Reconciliation inputs changed. Start a new request to review the current files.")
        result = await self.reco_worker(
            self.reco_request.model_copy(update={"review_state": state}), "run",
            start_reconciliation, reconciliation_status,
        )
        envelope = result.data or {}
        data = envelope.get("data") or {}
        if result.status != "done" or envelope.get("status") != "success":
            raise ProcessingInputError("Reconciliation could not finish. Check the reviewed inputs and prepare again.")
        await self.finish(data.get("output_path"), artifact_type, data.get("summary") or {}, result.warnings)

    async def reco_worker(self, request, mode, start, status):
        response = await start(request, job_mode=mode, installed_modules={})
        self.job_id = response.job_id
        try:
            while response.status in {"running", "stopping"}:
                await asyncio.sleep(0.4)
                response = await status(self.job_id)
            return response
        except asyncio.CancelledError:
            response = await status(self.job_id, stop=True)
            while response.status == "stopping":
                await asyncio.sleep(0.4)
                response = await status(self.job_id)
            raise

    async def run_conso(self):
        from Application.sidecar.conso_jobs import _CONSO_JOBS, build_job_response, start_conso_job, stop_conso_job, submit_missing_action
        from Application.sidecar.models import ConsoJobStartRequest, ConsoMissingActionRequest

        args = self.call.arguments
        request = ConsoJobStartRequest(
            base_dir=str(self.root), gstin_folder=self.folder, periods=list(self.call.periods),
            return_type=args["return_type"], validate=args.get("validate_flag", False),
        )
        response = await start_conso_job(request, installed_modules={}, open_outputs=False)
        self.job_id = response.job_id
        try:
            while response.status in {"running", "awaiting_input"}:
                if response.status == "awaiting_input":
                    choices = [action for action in response.available_actions
                               if not action.startswith(("download_", "import_"))]
                    command = await self.wait("Consolidation needs your input.", {
                        "conso": {"choices": choices, "missing": response.missing_payload,
                                  "supply_missing": "Use Fulminate to import or download any missing returns.",
                                  "prompt": _conso_prompt(response.input_prompt)},
                    })
                    await submit_missing_action(self.job_id, ConsoMissingActionRequest(
                        action=command["conso_action"],
                    ), download_available=False)
                await asyncio.sleep(0.4)
                response = build_job_response(self.job_id, _CONSO_JOBS[self.job_id])
            if response.status == "done" and response.result is None:
                await _CONSO_JOBS[self.job_id]["task"]
                response = build_job_response(self.job_id, _CONSO_JOBS[self.job_id])
            result = response.result or {}
            if result.get("cancelled"):
                self.status, self.message = "cancelled", "Consolidation cancelled."
                return
            summary = {key: result[key] for key in (
                "return_type", "validation_status", "periods_with_errors", "periods_with_mismatches", "period_summary",
            ) if key in result}
            warnings = list(response.errors)
            if response.progress and response.progress.needs_attention and not warnings:
                warnings.append("Review the workbook for missing periods or validation issues.")
            await self.finish(result.get("output_path"), "return_consolidation", summary, warnings)
        except (asyncio.CancelledError, Exception):
            await stop_conso_job(self.job_id)
            raise

    async def finish(self, path, artifact_type, summary, warnings):
        if not path:
            raise ProcessingInputError("No workbook was produced. Check the saved returns in Fulminate.")
        reference = await self.artifacts.register_processing_output(
            self.task_id, self.call.targets[0], self.call.periods[0],
            self.folder, artifact_type, Path(path),
        )
        self.output.update({
            "summary": summary, "warnings": public_values(list(warnings)),
            "workbook": reference,
        })
        if artifact_type in {"purchase_reco", "annual_8a_reco"}:
            self.output["requested_periods"] = list(self.call.periods)
            plan = self.review.get("missing_period_plan") or {}
            self.output["missing_periods"] = list(plan.get("periods") or [])
        self.status, self.message = "completed", "Workbook saved in Fulminate."


def _conso_prompt(prompt):
    if not prompt:
        return None
    return {"kind": prompt.get("kind"), "periods": prompt.get("periods", []),
            "count": len(prompt.get("items") or [])}
