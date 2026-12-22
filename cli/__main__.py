import argparse
import asyncio
import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import sys
from pathlib import Path

from cli.commands import add_named_commands, named_arguments
from cli.purchase_reco import add_template_command


def _parser():
    parser = argparse.ArgumentParser(prog="python -m cli", description="Reconcile local files or use Fulminate app tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tools", help="List available MCP tools.")
    commands.add_parser("schema", help="Show one tool's input schema.").add_argument("tool")
    call = commands.add_parser("call", help="Call an MCP tool by name.")
    call.add_argument("tool")
    call.add_argument("--input", metavar="FILE", help="Read a JSON object from FILE or - for stdin.")
    save = commands.add_parser("save", help="Save an MCP artifact to a new file.")
    save.add_argument("uri")
    save.add_argument("destination", type=Path)
    instructions = commands.add_parser("instructions", help="Read the canonical MCP instructions.")
    instructions.add_argument("--json", action="store_true")
    add_named_commands(commands)
    add_template_command(commands)
    return parser


def _arguments(source):
    if source is None:
        return {}
    try:
        data = json.load(sys.stdin) if source == "-" else json.loads(Path(source).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise ValueError("Could not read a JSON object from the input.") from None
    if not isinstance(data, dict):
        raise ValueError("Tool input must be a JSON object.")
    return data


async def _run(args, arguments):
    try:
        import httpx
        from mcp import types
        from Application.mcp_server import launcher
    except ModuleNotFoundError:
        return _error("The Fulminate CLI requires a build with the mcp-server module and its Python dependencies."), 1

    from Application.mcp_server.locator import RuntimeUnavailableError
    from Application.mcp_server.sidecar_client import BridgeConnectionError, SidecarResponseError

    try:
        if args.command == "instructions":
            resource, = await launcher.read_resource("fulminate://instructions")
            return resource.text, 0

        if args.command in {"tools", "schema"}:
            tools = await launcher.list_tools()
            if args.command == "tools":
                return [{"name": tool.name, "description": tool.description} for tool in tools], 0
            for tool in tools:
                if tool.name == args.tool:
                    return tool.input_schema, 0
            return _error("Tool is unavailable. Check the tools list and MCP Access."), 1

        if args.command == "save":
            if not args.uri.startswith("fulminate://artifacts/"):
                return _error("Use a Fulminate artifact URI from a tool result."), 1
            resource, = await launcher.read_resource(args.uri)
            data = (base64.b64decode(resource.blob) if isinstance(resource, types.BlobResourceContents)
                    else resource.text.encode("utf-8"))
            destination = args.destination.open("xb")
            try:
                with destination:
                    destination.write(data)
            except BaseException:
                args.destination.unlink(missing_ok=True)
                raise
            return {"status": "saved", "bytes": len(data)}, 0

        if getattr(args, "attach", False):
            attachment = await _attach(launcher, args, arguments["task_id"], arguments["question_id"])
            return attachment, int(not attachment.get("accepted"))

        options = {"client_label": "Fulminate CLI"}
        if getattr(args, "request_id", None):
            options["request_id"] = args.request_id
        result = await launcher.call_tool(args.tool, arguments, inline_artifacts=False, **options)
        payload = dict(result.structured_content or {})
        links = [item.model_dump(mode="json", by_alias=True, exclude_none=True)
                 for item in result.content if isinstance(item, types.ResourceLink)]
        if links:
            payload["resource_links"] = links
        if getattr(args, "named", False):
            payload = _without_delivery_paths(payload)
        if getattr(args, "named", False) and args.tool != "task_status":
            if payload.get("status") in {"failed", "cancelled"} and args.tool != "manage_task":
                return payload, 1
        return payload, int(result.is_error)
    except FileExistsError:
        return _error("Destination already exists. Choose a new file."), 1
    except OSError:
        return _error("Could not write the destination file."), 1
    except (RuntimeUnavailableError, BridgeConnectionError) as exc:
        return {"status": "error", "code": exc.code, "message": str(exc), "next_step": exc.next_step}, 1
    except SidecarResponseError as exc:
        if args.command == "save":
            code = exc.payload.get("code")
            if isinstance(code, str) and code.startswith("ARTIFACT_"):
                return {**_error(exc.payload.get("message", str(exc))), "code": code}, 1
            return _error("Fulminate rejected the artifact request. Check the URI and MCP Access."), 1
        return _attachment_error(exc), 1
    except httpx.RequestError:
        return _error("The connection was interrupted. Check Fulminate and recent tasks before submitting again."), 1
    except ValueError:
        return _error("Invalid input. Check the JSON input or artifact URI."), 1


def _error(message):
    return {"status": "error", "message": message}


def _attachment_error(exc):
    detail = exc.payload.get("detail") if exc.status_code in {400, 403, 404, 409, 413, 422, 503} else None
    return _error(detail if isinstance(detail, str) else str(exc))


def _without_delivery_paths(value):
    if isinstance(value, dict):
        return {key: _without_delivery_paths(item) for key, item in value.items() if key != "path"}
    if isinstance(value, list):
        return [_without_delivery_paths(item) for item in value]
    return value


async def _attach(launcher, args, task_id, question_id):
    from contextlib import ExitStack

    try:
        with ExitStack() as stack:
            notes = [args.tally_creditnotes] if args.tally_creditnotes else []
            files = [
                (role, (path.name, stack.enter_context(path.open("rb"))))
                for role, paths in (("workbook", [args.workbook] if args.workbook else []), ("table8a", args.table8a),
                                    ("tally_creditnotes", notes), ("two_b", args.two_b))
                for path in paths
            ]
            return await launcher.client.attach_purchase_inputs(task_id, question_id, files)
    except OSError:
        return _error("Could not read a selected input file.")


def _human(payload):
    if isinstance(payload, str):
        return payload
    if payload.get("status") == "error":
        return " ".join(str(payload[key]) for key in ("message", "next_step") if payload.get(key))
    if "tasks" in payload:
        rows = [f"{task['task_id']}  {task['status']}"
                + (" (approval pending)" if task.get("approval_status") == "pending" else "")
                for task in payload["tasks"]]
        if payload.get("next_cursor"):
            rows.append(f"Next cursor {payload['next_cursor']}")
        return "\n".join(rows) or "No recent tasks."
    if payload.get("accepted"):
        return " ".join(filter(None, (payload.get("tally_summary"), "Files accepted. Check task status for the next step.")))
    summary = payload.get("safe_summary") or payload.get("result") or {}
    lines = [str(payload.get("status_message") or payload.get("message")
                 or ("Fulminate is available." if payload.get("available") else "Fulminate is unavailable."
                     if "available" in payload else "Fulminate responded."))]
    tally_summary = (payload.get("attachment") or {}).get("tally_summary") or summary.get("tally_summary")
    if tally_summary:
        lines.append(tally_summary)
    if payload.get("task_id"):
        lines.append(f"{payload['task_id']}  {payload.get('status', '')}"
                     + (" (approval pending)" if payload.get("approval_status") == "pending" else ""))
    for key in ("question_id", "questions", "review_phases", "warnings"):
        if summary.get(key):
            lines.append(f"{key} {json.dumps(summary[key], separators=(',', ':'))}")
    for key in ("clients", "segments", "members", "candidates"):
        items = summary.get(key) or payload.get(key)
        if isinstance(items, list):
            lines.append(f"{key} {json.dumps(items, separators=(',', ':'))}")
    workbook = summary.get("workbook") or payload.get("result", {}).get("workbook") or {}
    references = [workbook.get("uri")]
    references.extend(item.get("resource_uri") for item in payload.get("artifacts", ()))
    references.extend(item.get("uri") for item in payload.get("resource_links", ()))
    lines.extend(f"Artifact {uri}" for uri in dict.fromkeys(references) if uri)
    if workbook.get("delivery_error"):
        lines.append(f"Workbook delivery issue {workbook['delivery_error']}")
    if payload.get("next_cursor"):
        lines.append(f"Next cursor {payload['next_cursor']}")
    if payload.get("attachment"):
        lines.append(_human(payload["attachment"]))
    for key in ("attachment_next_step", "next_step"):
        if payload.get(key):
            lines.append(payload[key])
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:2] == ["reco", "match"]:
        # Same routing as the skill launcher: offline, no app or MCP connection.
        from cli.reco_match import main as match_main

        return match_main(argv[2:])
    parser = _parser()
    if "--json" in argv:
        try:
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as parser_output:
                args = parser.parse_args(argv)
        except SystemExit as exc:
            if exc.code == 0:
                print(json.dumps({"status": "completed", "help": parser_output.getvalue()}))
                return 0
            if exc.code != 2:
                raise
            print(json.dumps(_error("Invalid command arguments. Run the command with --help."), separators=(",", ":")))
            print("Run the command with --help for valid arguments.", file=sys.stderr)
            return 2
    else:
        args = parser.parse_args(argv)
    if args.command == "template":
        return args.handler(args)
    if getattr(args, "local_purchase_reco", False):
        return args.handler(args)
    named = getattr(args, "named", False)
    try:
        if named:
            arguments = named_arguments(args, _arguments)
        else:
            arguments = _arguments(getattr(args, "input", None))
    except (argparse.ArgumentTypeError, ValueError) as exc:
        if not named:
            print(json.dumps(_error("Invalid input. Check the JSON input or artifact URI."), separators=(",", ":")))
            return 1
        if args.json:
            print(json.dumps(_error(str(exc)), separators=(",", ":")))
            return 2
        parser.error(str(exc))
    result, exit_code = asyncio.run(_run(args, arguments))
    machine = getattr(args, "json", False) or not (named or args.command == "instructions")
    if machine:
        print(json.dumps(result, separators=(",", ":")))
    elif isinstance(result, str):
        sys.stdout.write(result)
    else:
        print(_human(result), file=sys.stderr if exit_code else sys.stdout)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
