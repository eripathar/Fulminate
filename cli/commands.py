"""Named argument adapters for the MCP tool contracts."""
import argparse
from pathlib import Path
import re


def add_named_commands(commands):
    groups = {}

    def named(path, tool, help_text, **defaults):
        group, _, command = path.partition(" ")
        if command:
            if group not in groups:
                groups[group] = commands.add_parser(group).add_subparsers(required=True)
            parser = groups[group].add_parser(command, help=help_text)
        else:
            parser = commands.add_parser(group, help=help_text)
        parser.set_defaults(tool=tool, named=True, **defaults)
        parser.add_argument("--json", action="store_true", help="Emit one JSON value.")
        return parser

    named("status", "get_fulminate_status", "Check Fulminate availability.")
    listed = named("tasks list", "list_tasks", "List recent tasks.")
    listed.add_argument("--limit", type=int)
    listed.add_argument("--cursor")
    status = named("tasks status", "task_status", "Show task state and review details.")
    status.add_argument("task_id", type=_task_id)
    status.add_argument("--phase-id")
    status.add_argument("--member-ref")
    status.add_argument("--start", type=int)
    status.add_argument("--limit", type=int)
    named("tasks cancel", "manage_task", "Cancel a task.", action="cancel").add_argument("task_id", type=_task_id)
    reply = named("tasks reply", "manage_task", "Reply to the current processing question.", action="respond")
    reply.add_argument("task_id", type=_task_id)
    reply.add_argument("--input", required=True, help="JSON reply template from task status, or - for stdin.")
    named("clients list", "list_clients", "List saved clients.")
    named("clients search", "search_clients", "Search saved clients.").add_argument("query")
    named("segments list", "list_segments", "List saved segments.")
    named("segments members", "list_segment_members", "List segment members.").add_argument("segment")
    named("gst login", "gst_login", "Request GST portal login.").add_argument("--target", required=True)

    for action in ("list", "fetch"):
        returns = named(f"returns {action}", f"{action}_returns", f"{action.title()} GST return artifacts.")
        returns.add_argument("--target", required=True)
        periods = returns.add_mutually_exclusive_group(required=True)
        periods.add_argument("--period", action="append", dest="selected_periods", metavar="MMYYYY")
        periods.add_argument("--from-period")
        returns.add_argument("--to-period")
        returns.add_argument("--artifact", dest="artifacts", action="append", required=True)
        if action == "fetch":
            returns.add_argument("--overwrite-policy", choices=("skip_existing", "replace"))

    for group, suffix in (("notices", "notices"), ("appeals", "appeals"), ("drc03", "drc03s"), ("refunds", "refunds")):
        listed = named(f"{group} list", f"list_{suffix}", f"List saved {group} records.")
        listed.add_argument("--target", required=True)
        listed.add_argument("--cursor")
        fetch = named(f"{group} fetch", f"fetch_{suffix}", f"Fetch {group} from the GST portal.")
        fetch.add_argument("--target", required=True, help="Exact saved client or segment.")
        if group not in {"notices", "refunds"}:
            fetch.add_argument("--target-kind", choices=("client", "segment", "target"), default="target")
            fetch.add_argument("--period", action="append", dest="selected_periods", metavar="MMYYYY")

    from cli.purchase_reco import add_reco_commands

    add_reco_commands(commands)
    # App-backed saved-client start; `reco` stays the standalone supplied-file group shared with PyPI.
    reco = named("reconciliation", "reconciliation", "Start saved-client Purchase or GSTR 8A vs 2B reconciliation.")
    _processing_flags(reco)
    reco.add_argument("--kind", choices=("purchase_2b", "annual_8a_2b"))
    reco.add_argument("--register-source", choices=("picker", "attachment"))
    attach = named("tasks attach", None, "Supply files to an approved Purchase Reco or GSTR 8A vs 2B task.", attach=True)
    attach.add_argument("task_id", type=_task_id)
    attach.add_argument("--question-id", required=True)
    _file_flags(attach, required=False)
    attach.add_argument("--table8a", type=Path, action="append", default=[],
                        help="A Table 8A Excel or ZIP part for GSTR 8A vs 2B. Repeat for every part.")
    for kind in ("gstr1", "gstr2b", "gstr3b"):
        conso = named(f"conso {kind}", "consolidation", f"Start {kind.upper()} consolidation.", return_type=kind.upper())
        _processing_flags(conso)
        conso.add_argument("--validate", action="store_true", default=None)


def _processing_flags(parser):
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--period", action="append", dest="selected_periods", required=True, metavar="MMYYYY")
    parser.add_argument("--request-id", type=_request_id, help="Reuse the same ID and inputs after an interrupted start.")


def _request_id(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise argparse.ArgumentTypeError("Use 1 to 64 letters, digits, underscores or hyphens for --request-id.")
    return f"mcp_cli_{value}"


def _task_id(value):
    if not re.fullmatch(r"task_[0-9a-f]{32}", value):
        raise argparse.ArgumentTypeError("Use a task ID returned by Fulminate.")
    return value


def _file_flags(parser, *, required):
    parser.add_argument("--workbook", type=Path, required=required)
    parser.add_argument("--tally-creditnotes", "-tally-creditnotes", type=Path,
                        help="Optional Tally credit/debit note Voucher Register.")
    parser.add_argument("--two-b", type=Path, action="append", default=[])


def named_arguments(args, read_input):
    excluded = {"command", "tool", "named", "json", "input", "selected_periods", "target_kind",
                "workbook", "tally_creditnotes", "two_b", "attach", "request_id", "table8a"}
    payload = {key: value for key, value in vars(args).items() if key not in excluded and value is not None}
    periods = getattr(args, "selected_periods", None)
    if getattr(args, "attach", False) and bool(args.workbook) == bool(args.table8a):
        raise argparse.ArgumentTypeError("Supply either --workbook or --table8a.")
    if getattr(args, "table8a", None) and getattr(args, "tally_creditnotes", None):
        raise argparse.ArgumentTypeError("Tally credit/debit notes apply only to a purchase register.")
    if getattr(args, "two_b", None) and not (args.workbook or getattr(args, "table8a", None)):
        raise argparse.ArgumentTypeError("Supply --workbook or --table8a when selecting GSTR-2B files.")
    if getattr(args, "tally_creditnotes", None) and not args.workbook:
        raise argparse.ArgumentTypeError("Supply --workbook with --tally-creditnotes.")
    if args.tool in {"list_returns", "fetch_returns"}:
        if bool(payload.get("from_period")) != bool(payload.get("to_period")):
            raise argparse.ArgumentTypeError("Use --from-period and --to-period together.")
        if periods:
            payload.update({"period": periods[0]} if len(periods) == 1 else {"periods": periods})
    elif periods:
        payload["period"] = {"policy": "explicit", "periods": periods}
    if hasattr(args, "target_kind"):
        payload["target"] = {"kind": args.target_kind, "value": args.target}
    if getattr(args, "action", None) == "respond":
        reply = read_input(args.input)
        if set(reply) - {"task_id", "action", "question_id", "response"}:
            raise argparse.ArgumentTypeError("Use the current question's reply arguments.")
        if reply.get("task_id", args.task_id) != args.task_id or reply.get("action", "respond") != "respond":
            raise argparse.ArgumentTypeError("The reply must match this task and use action respond.")
        payload.update(reply)
    return payload
