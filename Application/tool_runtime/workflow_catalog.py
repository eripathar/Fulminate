from __future__ import annotations

from Application.tool_runtime.automation_contracts import WorkflowDefinition, WorkflowStep

REVIEWED_WORKFLOWS = {
    "monthly_gstr2b_download@1": WorkflowDefinition(
        workflow_ref="monthly_gstr2b_download@1",
        title="Monthly GSTR-2B download",
        steps=(WorkflowStep(step_id="download", tool_ref="fetch_returns@1"),),
    ),
}

# The process manager admits only reviewed definitions.
PLANNED_WORKFLOWS = {
    "download_then_consolidate@1": WorkflowDefinition(
        workflow_ref="download_then_consolidate@1",
        title="Download then consolidate",
        steps=(
            WorkflowStep(step_id="download", tool_ref="fetch_returns@1"),
            WorkflowStep(step_id="consolidate", tool_ref="consolidation@1"),
        ),
    ),
    "purchase_reconciliation@1": WorkflowDefinition(
        workflow_ref="purchase_reconciliation@1",
        title="Purchase reconciliation",
        steps=(WorkflowStep(step_id="reconcile", tool_ref="run_purchase_reconciliation@1"),),
    ),
    "notice_sync_and_download@1": WorkflowDefinition(
        workflow_ref="notice_sync_and_download@1",
        title="Notice sync and download",
        steps=(
            WorkflowStep(step_id="capture", tool_ref="sync_notices_detailed@1"),
        ),
    ),
}
