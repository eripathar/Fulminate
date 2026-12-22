# Fulminate CLI

**Simplify. Innovate. Validate. Automate.**

Two ways to work:

| Mode | Requirements |
| --- | --- |
| Reconcile supplied files | No running app or saved client needed. |
| Work with saved app data | Running Fulminate app on the same Windows host and user, with the necessary MCP permissions. |

## Reconcile local files

A CLI-enabled Windows package already includes these commands in `fulminate.cmd`; Fulminate need not be running. Without the app, install the standalone `fulminate` package from PyPI (see below).

In a Windows source checkout, run `StartFulminate.bat` once to prepare Python. Then run CLI commands from the repository root with the same interpreter:

```powershell
& .\node_modules\.fulminate-setup\venv\Scripts\python.exe -m cli --help
```

```powershell
fulminate reco purchase-2b --period 042026 --workbook .\books.xlsx --two-b .\return.json --out .\reconciliation.xlsx --json
```

Processing runs offline. No running application or saved client is required. Verify outputs independently. `reco inspect`, `reco settings`, `reco share`, `reco match` and `template` work the same way.

See [Python & AI Skills](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/README.md) for getting started and the [Python & CLI reference](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md) for options, review, settings, sharing and errors.

## Connect an AI app

In Fulminate, open **Settings → MCP Access → MCP Configuration** as an administrator. With a Setup Lite Portable bundle, finish setup first. Choose **Copy Config** and **Show in folder** on the row for your AI app. On Windows, File Explorer selects the configuration file if it exists. Open it in a text editor.

| AI app | Configuration file | Where to paste |
| --- | --- | --- |
| Claude Desktop | `%APPDATA%\Claude\claude_desktop_config.json` | Inside `mcpServers` |
| Antigravity | `%USERPROFILE%\.gemini\config\mcp_config.json` | Inside `mcpServers` |
| ChatGPT Desktop or Codex | `config.toml` in `%CODEX_HOME%`, or `%USERPROFILE%\.codex` if `CODEX_HOME` is unset | At the end of the file |

In a JSON file, put one comma between the Fulminate entry and any adjacent server entries. If you already have a Fulminate entry, replace it in place. If there is no `mcpServers` section, add `"mcpServers": { }` inside the top-level braces, with a comma between it and any other settings. Paste the copied entry between that section's braces. Create the named file with a top-level JSON object if the folder exists and the file is missing.

For ChatGPT Desktop, use a local Codex session. ChatGPT Desktop's local Codex host and Codex CLI use the TOML block from the **ChatGPT / Codex** row. Remove the old Fulminate block if there is one, keep other server blocks, and paste the new block at the end. Save the file and restart the AI app.

In Antigravity, choose **Plugins** in the left sidebar, then **Installed** in the upper right. Find the **MCP Servers** row and the icon immediately to the left of **+**. Expand **MCP Servers** to check the connection. A connected `fulminate` entry has a green dot and shows its enabled tool count. Some installations also have `mcp_config.json` in `%USERPROFILE%\.gemini\antigravity` or `%USERPROFILE%\.gemini\antigravity-ide`. Use the configuration file your installation reads.

Fulminate can be closed when the AI app connects. `get_fulminate_status` reports whether Fulminate is reachable. After you open Fulminate or change its tool permissions, refresh the tool list in the AI app. If you previously installed the Fulminate desktop extension from a production `.mcpb`, uninstall it before enabling this entry to avoid duplicate tools.

Close the AI app or disconnect Fulminate MCP before updating or repairing the bundle. Reconnect after updating in the same folder. If you move the bundle, copy its configuration again and replace the old entry.

## Working with saved app data

Keep Fulminate running on the same Windows host and under the same Windows user. Packages built with `mcp-server` include `fulminate.cmd` and bundled Python in both Desktop and WebServer. Start Desktop with `Fulminate.exe` or WebServer with `StartFulminate.bat`, then call the extracted CLI from PowerShell.

```powershell
& 'C:\Apps\Fulminate\fulminate.cmd' status --json
& 'C:\Apps\Fulminate\fulminate.cmd' instructions
```

The wrapper keeps your working directory, so relative input and output paths are resolved where you ran it. In a checkout, activate the project's Python environment and run `python -m cli` at the app root. The CLI uses existing **MCP Access** permissions and host approvals. Agent display names share the connector's authority.

```powershell
python -m cli --help
python -m cli instructions
python -m cli tools
python -m cli schema consolidation
python -m cli clients search 'Saved client'
python -m cli returns list --target SAVED_CLIENT_ID --period 042026 --artifact gstr2b_json --json
python -m cli conso gstr2b --client-id SAVED_CLIENT_ID --period 042026 --validate --json
```

`status`, `tasks`, `clients`, `segments`, `gst`, `returns`, `notices`, `appeals`, `drc03`, `refunds`, `reconciliation` and `conso` wrap app-backed MCP tools. `refunds fetch` checks every filing year and takes no period. Use a command's `--help` for flags. Run plain `fulminate.cmd tools` for the connector's current tool list in JSON. When the app is unavailable, discovery can show only the status tool. After changing MCP Access, refresh the AI client's tool list before comparing it with the CLI.

For advanced calls, `call TOOL --input FILE` sends a JSON object using the schema from `schema TOOL`. Use `--input -` for stdin. Omit input for tools that take no arguments.

### Processing tasks

The `reconciliation` command (the MCP `reconciliation` tool) and app-backed Consos require a saved client and explicit periods. Start saved-client reconciliation with `reconciliation`, not the standalone `reco purchase-2b` command. `--kind` is `purchase_2b` (default) or `annual_8a_2b`, which needs periods from one financial year. `--register-source` is `picker` (default) or `attachment` to supply files with `tasks attach`. For attachments, keep multipart portal filenames and include the summary and all detail parts. Each supplied return must match the client and a selected month. Saved data can supply other selected months for the authorized app task.

If the start response needs approval or the register question is not ready yet, keep the task ID. Once Fulminate asks for the register, read the current question ID from `tasks status` and attach the chosen files.

```powershell
python -m cli reconciliation --client-id SAVED_CLIENT_ID --period 042026 --json
python -m cli reconciliation --client-id SAVED_CLIENT_ID --period 042026 --period 052026 --register-source attachment --request-id apr-may-26 --json
python -m cli reconciliation --client-id SAVED_CLIENT_ID --kind annual_8a_2b --period 042025 --json
python -m cli tasks status TASK_ID --json
python -m cli tasks attach TASK_ID --question-id QUESTION_ID --workbook .\books.csv --two-b .\returns_r2b_example_summary.json --two-b .\returns_r2b_example_1.json --json
python -m cli tasks attach TASK_ID --question-id QUESTION_ID --table8a .\table8a_part1.xlsx --table8a .\table8a_part2.xlsx --json
python -m cli tasks status TASK_ID --phase-id grouping --start 0 --limit 50 --json
python -m cli tasks reply TASK_ID --input .\reply.json --json
python -m cli save 'ARTIFACT_URI' '.\workbook.xlsx'
```

For Tally attachments, pass the B2B Voucher Register as `--workbook` and use `--tally-creditnotes FILE` for separate notes. If Tally's columns changed, `reco inspect` lists them by column number; map missing fields with `--mapping FILE` or `--tally-cdn-mapping FILE`. Use the current question ID after any approval, and check the same task before retrying an attachment.

For review, use the current `question_id` and the exact response from the task's reply guidance. `tasks reply` also accepts stdin. Wait two seconds between status requests. A successful command can return a task that is awaiting approval, working, or waiting for input. Check the task's status and workbook reference before attempting delivery. `save` refuses to overwrite an existing file. Artifact expiry, access denial, and the 12 MiB raw delivery limit can affect delivery after processing completes in Fulminate.

Named commands print a short summary or one JSON value with `--json`. Exit code `0` means a successful exchange, `1` means a rejected or failed operation or delivery, and `2` means invalid command usage. The JSON uses backend statuses such as `working`, `input_required`, and `completed`, with approval and artifact fields reported separately.

If a start response is interrupted, check recent tasks first. `reconciliation` and Conso commands accept a unique `--request-id` at first submission. Reuse it with the same tool and input arguments in the same running Fulminate instance. Attachments follow the task's current register question independently of the start ID.

For local shell agents on the same Windows computer as the installed app, install the `fulminate` skill by copying the app package's `cli/SKILL.md` and `cli/RECO_SKILL.md` into the host's configured skills directory as `fulminate/SKILL.md` and `fulminate/RECO_SKILL.md`. The skill routes supplied files to the bundled standalone commands, following `RECO_SKILL.md`, and saved-client or portal work to the running app. It ships only with the app and is not offered through skills.sh or the marketplace. Configure its shell to use the full path to the extracted `fulminate.cmd`.
