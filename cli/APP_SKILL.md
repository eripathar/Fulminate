---
name: fulminate
description: Reconcile supplied GST files with the bundled CLI in the Fulminate Windows app package, even when the app is closed. Work with saved clients, GST returns, portal tasks, reconciliation and consolidation through the running app using its CLI or MCP tools.
---

# Fulminate

Simplify. Innovate. Validate. Automate.

Work offline with supplied files. If the task requires a saved client or GST portal access, use the running application, even when files are supplied.

| What the user wants | Where to start |
|---|---|
| "Reconcile these purchase registers and GSTR-2B files." | `fulminate.cmd reco ...`; follow [RECO_SKILL.md](RECO_SKILL.md). The app need not be running. |
| "Give me a blank register." | `fulminate.cmd template ...`; follow [RECO_SKILL.md](RECO_SKILL.md). |
| "Prepare letters for these unmatched invoices." (completed Purchase Reco workbook) | `fulminate.cmd reco share`; follow [RECO_SKILL.md](RECO_SKILL.md). |
| "Reconcile or consolidate this saved client's GST data." | App CLI (`reconciliation`, `conso`) or Fulminate MCP. Requires the running app. |
| "Get data from the GST portal." | App CLI or Fulminate MCP, within MCP Access permissions and host approvals. Never use another portal route. |

## Choose an available interface

In an extracted Windows app package, call the full path to `fulminate.cmd`. It already includes the standalone commands; do not install the PyPI package. In a Windows source checkout, use the Python prepared by `StartFulminate.bat` as shown in the [CLI guide](README.md#reconcile-local-files).

For supplied files, read `RECO_SKILL.md` and use the bundled standalone commands. For saved-client and portal work, check whether the running app is reachable:

- **CLI:** use the same Windows host and Windows user as Fulminate. Read `instructions`; discover the current tools and arguments with `tools`, `schema TOOL` and `COMMAND --help`. Use `--json` on named commands.
- **MCP:** if the host already exposes Fulminate MCP tools, read their instructions and schemas and check `get_fulminate_status` before starting app-backed work. Do not assume that the agent has local shell or file access.

Use whichever interface is available and authorized — CLI or MCP. Both connect to the running Fulminate application and respect its access controls and host approvals. Agent names identify requests visually; they share the connector's authority and do not grant extra permissions.

If the app is unavailable, explain what cannot be done. Continue with supplied files offline where the bundled CLI is available; do not attempt saved-client or portal work through another route.

## Saved-client work

Identify the saved client and explicit return periods before starting a reconciliation or consolidation.

For example, “Reconcile April 2026 for this saved client”:

```
& 'C:\Apps\Fulminate\fulminate.cmd' reconciliation --client-id CLIENT_ID --period 042026 --json
```

Use `--period MMYYYY` for each selected month. Add `--register-source attachment` to supply files, or use the default picker. Include `--request-id ID` for a safe retry. For consolidation, discover the supported `conso` commands or use the authorized MCP tool. For MCP, use the corresponding tool's live schema rather than treating CLI flags as tool arguments.

### Follow the task

1. Retain the returned task ID. Use `tasks status TASK_ID --json` to check progress, pending questions or the completed workbook URI. For MCP, use the corresponding task-status tool. Check whether approval is pending. For CLI polling, wait two seconds between status requests. A successful exchange is not necessarily a completed task.
2. For saved-client Purchase Reco, use the picker or `tasks attach` with the current question ID when Fulminate requests the register. Include all parts of supplied multipart returns.
3. For annual GSTR-9 Table 8A vs GSTR-2B, start `reconciliation` with kind `annual_8a_2b` and periods from one financial year. When asked to choose saved Table 8A parts, ask which files make up one download. When asked for files, attach every part with `tasks attach --table8a`.
4. Explain review questions in GST terms. Use the current question ID and reply template; for CLI, submit it with `tasks reply TASK_ID --input FILE --json`. **Only for saved-client Purchase Reco:** if the sole outstanding question is missing invoice values, announce and compute all affected rows, then continue. If other decisions are pending, ask the user. This exception does not apply to standalone Reco.
5. Confirm task completion and the returned workbook URI. For CLI, use `save URI DESTINATION` to write a new file. For MCP, follow its actual artifact-delivery capability. Do not report a file as delivered if approval, access or delivery is still pending.

After an interrupted start, check recent tasks. If a Reco or Conso start included `--request-id`, reuse that ID with the same arguments in the same running app. Check task state before repeating an attachment.

## Working with the user

Talk in terms of clients, invoices, GST, ITC and the work that still needs attention. Explain decisions and blockers without making the user learn the CLI or MCP. Report actual task results, unresolved questions and delivery limitations; do not invent a completed job or workbook.

This is not a replacement for professional work. A completed download or reconciliation does not certify its correctness; verify results before relying on them.
