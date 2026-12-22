"""Command line entry point for standalone Fulminate tools."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from importlib.util import find_spec
import io
import json
from pathlib import Path
import sys


def _has_module(name):
    root, *parts = name.split(".")
    spec = find_spec(root)
    return spec is not None and any(
        Path(location, *parts).with_suffix(".py").is_file()
        for location in spec.submodule_search_locations or ()
    )


def _print_skill(args):
    try:
        skill = files("fulminate").joinpath("RECO_SKILL.md").read_text(encoding="utf-8")
    except OSError:
        message = "This installation is missing the bundled skill. Install the standalone Fulminate package."
        if args.json:
            print(json.dumps({"status": "error", "code": "SKILL_UNAVAILABLE", "message": message}))
        else:
            print(message, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"status": "completed", "skill": skill}))
    else:
        print(skill, end="")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    as_json = "--json" in argv
    argv = [arg for arg in argv if arg != "--json"]
    reco_available = _has_module("cli.purchase_reco") and _has_module(
        "Application.processing.reco.purchase_2b.service"
    )
    available = {"reco"} if reco_available else set()
    if argv and argv[0] in {"conso", "reco"} - available:
        message = f"The '{argv[0]}' command is not included in this installation of fulminate."
        if as_json:
            print(json.dumps({"status": "error", "code": "MODULE_UNAVAILABLE", "message": message}))
        else:
            print(message, file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(prog="fulminate", description="Standalone GST tools")
    try:
        installed_version = version("fulminate")
    except PackageNotFoundError:
        installed_version = "(uninstalled source)"
    if reco_available and argv[:2] == ["reco", "match"]:
        # Same routing as the skill launcher: the adapter owns its arguments and JSON contract.
        from cli.reco_match import main as match_main

        return match_main([*argv[2:], *(["--json"] if as_json else [])], version=installed_version)
    parser.add_argument("--version", action="version", version=f"%(prog)s {installed_version}")
    parser.add_argument("--json", action="store_true", help="Return a single JSON result.")
    commands = parser.add_subparsers(required=True)
    skill = commands.add_parser("skill", help="Print offline instructions for shell-capable agents")
    skill.add_argument("--json", action="store_true", help="Return the skill Markdown in a JSON result.")
    skill.set_defaults(handler=_print_skill, json=as_json)
    if reco_available:
        from cli.purchase_reco import add_reco_commands, add_template_command

        add_template_command(commands, as_json=as_json)
        add_reco_commands(commands, as_json=as_json)

    if not as_json:
        args = parser.parse_args(argv)
        return args.handler(args)
    try:
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as parser_output:
            args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code == 0:
            info = {"version": installed_version} if "--version" in argv else {"help": parser_output.getvalue()}
            print(json.dumps({"status": "completed", **info}))
            return 0
        if exc.code != 2:
            raise
        print(json.dumps({
            "status": "error", "code": "INVALID_ARGUMENTS",
            "message": "Invalid command arguments. Run the command with --help.",
        }))
        return 2
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
