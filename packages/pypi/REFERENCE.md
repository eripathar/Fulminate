# Fulminate Reco reference

[Python quick start](README.md) · [Windows application CLI](../../cli/README.md)

## Common options

`python -m fulminate reco purchase-2b` compares a purchase register with GSTR-2B locally. Run it with `--help` for the full option list.

| Option | Use |
| --- | --- |
| `--period MMYYYY` | Repeat for each month you want to reconcile. |
| `--two-b FILE.json` | Supply each original GSTR-2B file, including every part of a split return. |
| `--workbook FILE` | Supply the purchase register as a workbook or CSV. For Tally, supply the B2B Voucher Register and add `--tally-creditnotes FILE.xlsx` if you have a separate register for credit and debit notes. |
| `--out FILE.xlsx` | Write the workbook to a fresh path in an existing folder. |

A known company GSTIN mismatch stops the run. If the register has no company GSTIN, confirm both inputs belong to the same business. GSTR-2B validation identifies unsupported populated sections, malformed collections and invalid amounts by period and source location. Rejected documents are skipped during matching.

### Inspect and map a register

```sh
python -m fulminate reco inspect --workbook books.xlsx --json
```

Use `--sheet`, `--header-row` and `--mapping` to override detection. Explicit header row numbers range from 1 to 10,000. Use `--first-data-row` to override the first data row in a standard purchase register. Tally finds its own data rows, and invalid amounts identify the source file, worksheet, row and column.

If headers changed, use the numbered columns and accepted field names from inspection or the mapping error. Save a JSON object such as `{"Invoice number": 5}` and pass it with `--mapping FILE`. For the separate Tally notes register, use `--tally-cdn-mapping FILE`, `--tally-cdn-sheet` or `--tally-cdn-header-row` as needed.

### Templates

Run `python -m fulminate template` to list the blank Excel templates. Use `template purchase`, `template sales` or `template random` to save a template in the current folder. Add `--out FILE.xlsx` to choose a fresh path in an existing folder and `--json` to get the saved path in `output`.

## Settings

Run `python -m fulminate reco settings --json` to see the standalone defaults and accepted settings. Supply a flat JSON object with `--settings FILE.json` to override specific defaults for a run. For example, `{"show_match_step": true, "export_party_name_source": "books"}` enables the match step column and uses party names from books.

You can save `effective_settings` from a completed or review-required result and use it as your settings file. For Tally imports, `ignore_reverse_charge` defaults to `true`. The separate `purchase_reco_exclude_rcm` setting applies on the GSTR-2B side. Use the Windows application for SysGen validation.

## Review and JSON output

Use `--json` for a single JSON result. Add `--prepare-only` to preview the input and review questions before writing a workbook.

1. When `status` is `review_required`, save the returned `answer_template` and record your decisions in it. Keep its `input_fingerprint` and use JSON booleans for switches.
2. Use `--review-page N` for more rows or group members and `--review-question` to focus on one question. A decision on a group key applies to all its members.
3. Rerun with the same inputs and `--answers FILE.json`. To write the workbook, omit `--prepare-only` and provide `--out`. If the response includes `answer_errors`, use the returned template to correct those decisions. Prepare a fresh template after changing inputs, mappings or effective settings.

A completed reconciliation returns the workbook path and an `audit` with row counts, correction warnings, the input fingerprint and signed tax totals as decimal strings.

| Audit field | What it measures |
| --- | --- |
| `books_effective_tax` | Tax on the selected Books basis. |
| `two_b_source_tax` | Signed GSTR-2B source amounts before amendments are projected and exclusions applied. |
| `two_b_flagged_available_tax` | Amounts flagged as available ITC and non-RCM on the final 2B source sheet. Assess eligibility separately before filing. |

## Exit codes and errors

| Exit | Meaning |
| --- | --- |
| `0` | Completed. Read `output` for a saved file when the command produces one. |
| `1` | Processing error or unavailable command. |
| `2` | Invalid arguments. |
| `3` | Review required. The skill launcher also uses this exit for `setup_required`. |
| `130` | Interrupted. |

When `status` is `error`, read `code`, `message` and any `details`. For example, `INPUT_ERROR` identifies a problem with the supplied inputs or options, `IO_ERROR` points to a file access or save problem, and `EXPORT_ERROR` means the workbook failed validation.

### Memory limits

For `MEMORY_SAFETY_STOP`, check `reason`. `AVAILABLE_MEMORY` means available system RAM fell below the default 1 GiB reserve. `CANDIDATE_PAIR_LIMIT` means the matcher reached its limit on potential pairs. An allocation failure may omit `reason` or surface as `ENGINE_ERROR`.

On a constrained machine, set `FULMINATE_MIN_AVAILABLE_MEMORY_MIB` to a positive integer in the environment of a single run. The CLI reports the override on stderr, and an invalid value is an input error. Lowering the reserve increases the risk of running out of memory. It affects the check on system-wide available RAM. The separate candidate-pair limit still applies.

## Share a completed reconciliation

`reco share` reads the finished workbook and prepares drafts for review while leaving the workbook intact.

| `--finding` | Includes |
| --- | --- |
| `books_only` (default) | Documents in the purchase register that are missing from GSTR-2B. |
| `two_b_only` | Documents in GSTR-2B that are missing from the purchase register. |
| `mismatch` | Matched documents with discrepancies. |

Repeat `--finding` to combine sections. For suppliers, run `--summary-only` first to see positions and counts for your findings. Then use `--recipient supplier` with `--supplier N` or `--gstin GSTIN` to select one supplier.

```sh
python -m fulminate reco share --workbook reconciliation.xlsx --finding books_only --summary-only
python -m fulminate reco share --workbook reconciliation.xlsx --finding books_only --recipient supplier --supplier 1 --out supplier-review.html
```

Share returns JSON. By default it returns copy-ready text for short batches or one HTML file when there are many or long messages. Use `--format text` or `--format html` to choose explicitly, or `--out FILE.html` for a specific HTML path. Review the drafts before sending.

## Generic document matching

```sh
python -m fulminate reco match --schema --json
python -m fulminate reco match --input prepared.json --out result.json --json
```

Use this command when you can prepare documents in the returned schema. The caller reads the original files, prepares the request, and presents and reviews the results. Fulminate validates the request and writes matching results to a fresh JSON file. Add `--sparse` to both commands for the sparse-register schema and review-only candidates (exit `3`). The same operation is available through the Reco skill launcher and the Windows application CLI.

## Agent installation

The Fulminate marketplace plugin `fulminate-reco` installs the [standalone Reco skill](../../plugins/fulminate-reco/skills/fulminate-reco/SKILL.md). You can also install the skill on its own. For saved clients or GST portal work, use the [Windows application's separate skill](../../cli/README.md#connect-an-ai-app).

| Distribution | Where the Python engine comes from |
| --- | --- |
| Marketplace plugin or individual GitHub skill | A compatible installed runtime, the matching PyPI package, or a matching wheel you supply. |
| Release skill ZIP | The included Fulminate wheel. Setup may download its other dependencies. |
| Windows or Ubuntu offline plugin ZIP | The included Fulminate and dependency wheels. Choose the ZIP for the host running Python. These ZIPs require CPython 3.12 or 3.13 on x64. |

Get ZIPs and their checksums from the same [tagged release](https://github.com/eripathar/Fulminate/releases). A hosted sandbox must allow compatible Python and local package installation and provide a writable environment. Check [host compatibility and verification](DEVELOPMENT.md#compatibility-and-manual-acceptance) before using client files.

### Install on your host

| Host | Install or update |
| --- | --- |
| Claude Code | Run `claude plugin marketplace add eripathar/Fulminate` and `claude plugin install fulminate-reco@fulminate`. To update, run `claude plugin marketplace update fulminate` and `claude plugin update fulminate-reco@fulminate`. |
| Codex | Run `codex plugin marketplace add eripathar/Fulminate` and `codex plugin add fulminate-reco@fulminate`. To update, run `codex plugin marketplace upgrade fulminate`. |
| Skills CLI hosts | Run `npx skills add eripathar/Fulminate --skill fulminate-reco -a <agent>`. Use `-a claude-code` or `-a codex` to install just the skill on those hosts. Use `npx skills check` and `npx skills update` for updates. |
| Claude chat and Cowork | Upload the skill ZIP in **Customize → Skills**. For a plugin, add the Fulminate marketplace or upload the plugin ZIP under **Customize → Plugins**. Replace uploaded ZIPs to update them. |
| ChatGPT Business, Enterprise, Healthcare and Edu | Upload the skill ZIP in **Skills → Add**. Workspace admins can import the marketplace in **Admin → Plugins**. Upload or import again to update. |
| Hermes | Install the skill with `hermes skills install <identifier>` and update with `hermes skills update`. Use `python -m fulminate` directly when Hermes omits the launcher. |
| OpenClaw | From a clone, run `openclaw skills install ./plugins/fulminate-reco/skills/fulminate-reco` or `openclaw plugins install ./plugins/fulminate-reco`. Reinstall the local skill or run `openclaw plugins update fulminate-reco`. |

### Reco skill runtime

Start with `doctor`. If the launcher returns `setup_required`, get explicit approval before running setup with `--consent`.

```sh
python "<installed skill>/run.py" doctor --json
python "<installed skill>/run.py" setup --consent --json
python "<installed skill>/run.py" selftest --json
```

Setup reuses a compatible runtime or creates a private environment in the user cache. Set `FULMINATE_SKILL_CACHE_DIR` to choose another writable location outside the skill. For a GitHub skill with a local wheel, add `--wheel FILE.whl` to setup and use the exact engine version pinned in `SKILL.md`. The ZIPs use their included wheels.

`doctor` checks runtime readiness. `selftest` runs a fictional reconciliation and checks its matches and signed tax totals. To run a workflow, replace `python -m fulminate` in the examples with `python "<installed skill>/run.py"`. The launcher validates results and can create missing output folders outside the installed skill.

With the Python package installed, `python -m fulminate skill` prints the skill instructions. Add `--json` to read them from the `skill` field.

See [Development and release verification](DEVELOPMENT.md) for packaging and test evidence.
