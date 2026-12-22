"""Operate Fulminate offline; never install packages or use the network."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib
import importlib.machinery
import importlib.util
from importlib import metadata
import io
import json
import os
from pathlib import Path
import re
import sys


SKILL_DIR = Path(__file__).resolve().parent
MIN_PYTHON = (3, 12)


def validate_resources(root, manifest):
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("The bundle has no resource manifest. Obtain a complete release ZIP.")
    root = root.resolve()
    for name, digest in files.items():
        relative = Path(name)
        if relative.anchor or ".." in relative.parts or "\\" in name:
            raise ValueError("The bundle contains an invalid resource path. Obtain a complete release ZIP.")
        path = root / relative
        try:
            if not path.resolve().is_relative_to(root):
                raise ValueError(f"The bundle resource path is invalid: {name}. Obtain a complete release ZIP.")
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            raise ValueError(f"The bundle resource is missing: {name}. Obtain a complete release ZIP.") from None
        except (OSError, RuntimeError):
            raise ValueError(f"The bundle resource is unreadable: {name}. Obtain a complete release ZIP.") from None
        if actual != digest:
            raise ValueError(f"The bundle resource changed: {name}. Obtain a complete release ZIP.")


def import_requirement(name):
    # Distribution-to-module mapping only; constraints come from engine metadata.
    # Literal imports also keep public-source boundary checks fully resolvable.
    loaders = {
        "defusedxml": lambda: importlib.import_module("defusedxml"),
        "loguru": lambda: importlib.import_module("loguru"),
        "openpyxl": lambda: importlib.import_module("openpyxl"),
        "pandas": lambda: importlib.import_module("pandas"),
        "psutil": lambda: importlib.import_module("psutil"),
        "pydantic": lambda: importlib.import_module("pydantic"),
        "rapidfuzz": lambda: importlib.import_module("rapidfuzz"),
        "xlrd": lambda: importlib.import_module("xlrd"),
        "packaging": lambda: importlib.import_module("packaging"),
    }
    return loaders[name]()


def bundled_distribution(vendor, name):
    if vendor is None:
        return None
    return next(iter(metadata.distributions(name=name, path=[str(vendor)])), None)


def import_bundled(name, vendor):
    """Load one bundled helper ahead of an incompatible host copy."""
    spec = importlib.machinery.PathFinder.find_spec(name, [str(vendor)])
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def check_requirements(requirements, vendor=None):
    from packaging.requirements import Requirement

    problems = []
    for text in requirements:
        requirement = Requirement(text)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        name = requirement.name.replace("-", "_")
        try:
            actual = metadata.version(requirement.name)
            bundled = None
            if actual not in requirement.specifier:
                # A compatible host copy wins; the bundled copy covers an incompatible one.
                bundled = bundled_distribution(vendor, requirement.name)
                if bundled is None or bundled.version not in requirement.specifier or name in sys.modules:
                    problems.append(f"Requires {text}; found {actual}.")
                    continue
            if bundled is not None:
                if name == "rapidfuzz":
                    os.environ["RAPIDFUZZ_IMPLEMENTATION"] = "python"
                module = import_bundled(name, vendor)
            else:
                module = import_requirement(name)
            if name == "pydantic":
                importlib.import_module("pydantic_core")
            if name == "rapidfuzz":
                from rapidfuzz import fuzz
                fuzz.ratio("runtime", "runtime")
            if module is None:
                raise ImportError(name)
        except Exception as exc:
            problems.append(f"Cannot load {text} ({type(exc).__name__}).")
    return problems


def prepare_runtime():
    if sys.version_info < MIN_PYTHON:
        raise ValueError("Python 3.12 or later is required.")
    manifest_path = SKILL_DIR / "runtime.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None
    if manifest is None and (SKILL_DIR / "lib").exists():
        raise ValueError("The bundled runtime manifest is missing. Obtain a complete release ZIP.")
    vendor = None
    if manifest is not None:
        validate_resources(SKILL_DIR, manifest)
        lib = SKILL_DIR / "lib"
        if not (lib / "fulminate/__main__.py").is_file():
            raise ValueError("The bundled engine is missing. Obtain a complete release ZIP.")
        sys.path.insert(0, str(lib))
        vendor = lib / "vendor"
        sys.path.insert(0, str(vendor / "skill-support"))
        sys.path.append(str(vendor))
        # Only the bundled RapidFuzz implementation omits native extensions.
        spec = importlib.util.find_spec("rapidfuzz")
        if spec and spec.origin and Path(spec.origin).resolve().is_relative_to(vendor.resolve()):
            os.environ["RAPIDFUZZ_IMPLEMENTATION"] = "python"
    try:
        distribution = metadata.distribution("fulminate")
    except metadata.PackageNotFoundError:
        raise ValueError("Install a compatible Fulminate package or use the bundled release ZIP.") from None
    match = re.search(r'engine-requirement:\s*"([^"]+)"', (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8"))
    if not match:
        raise ValueError("The skill has no declared engine requirement.")
    try:
        from packaging.requirements import Requirement
    except ImportError:
        raise ValueError("The packaging helper is unavailable. With explicit consent, install packaging in this Python environment, or use the complete release ZIP.") from None
    expected = Requirement(match.group(1))
    if distribution.version not in expected.specifier:
        raise ValueError(f"This skill requires {expected}; found {distribution.version}.")
    requirements = manifest["requirements"] if manifest else distribution.requires or []
    if manifest and distribution.version != manifest["version"]:
        raise ValueError("The skill manifest and bundled engine versions differ.")
    problems = check_requirements(requirements, vendor)
    if problems:
        raise ValueError(" ".join(problems) + " Obtain compatible dependencies with explicit consent, or use another runtime.")
    engine = importlib.import_module("fulminate.__main__")
    expected_root = SKILL_DIR / "lib/fulminate" if manifest else Path(distribution.locate_file("fulminate"))
    if not Path(engine.__file__).resolve().is_relative_to(expected_root.resolve()):
        raise ValueError("The executing engine does not belong to the selected installation.")
    return engine.main, distribution.version


def prepare_output(argv):
    argv = [arg for arg in argv if arg != "--json"]
    if any(flag in argv for flag in ("--help", "-h", "--version")):
        return None
    from fulminate.cli.purchase_reco import add_arguments, add_template_command

    parser = argparse.ArgumentParser(prog="fulminate")
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers()
    add_template_command(commands)
    reco = commands.add_parser("reco").add_subparsers(required=True)
    add_arguments(reco.add_parser("purchase-2b"))
    is_share = argv[:2] == ["reco", "share"]
    if is_share:
        try:
            from fulminate.cli.reco_share import add_share_command
        except ModuleNotFoundError as exc:
            if exc.name != "fulminate.cli.reco_share":
                raise
            raise ValueError("The selected engine does not include Share. Obtain the updated matching package.") from None
        add_share_command(reco)
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        try:
            args = parser.parse_args(argv)
        except SystemExit:
            return None  # The engine returns its usual help or argument error.
    if is_share and getattr(args, "summary_only", False):
        return None  # Supplier discovery writes no file.
    if is_share and args.out is None:
        try:
            from fulminate.cli.reco_share import default_output_path
        except ImportError:  # Older engines accept a single --finding.
            path = args.workbook.with_name(f"{args.workbook.stem} - {args.finding} communications.html").absolute()
        else:
            path = default_output_path(args)
        if path.resolve().is_relative_to(SKILL_DIR):
            raise ValueError("Choose --out outside the installed skill for HTML delivery.")
        return path
    if not getattr(args, "out", None) or getattr(args, "prepare_only", False):
        return None
    path = args.out.absolute()
    suffix = ".html" if is_share else ".xlsx"
    if path.suffix.lower() != suffix:
        raise ValueError(f"Choose a new {suffix} output path.")
    if os.path.lexists(path):
        raise ValueError("The output file already exists. Choose another path.")
    if path.resolve().is_relative_to(SKILL_DIR):
        raise ValueError("Choose a writable output directory outside the installed skill.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def validate_result(payload, code, expected_output):
    if not isinstance(payload, dict):
        raise ValueError("Fulminate did not return a JSON object.")
    status = payload.get("status")
    if status == "error" and code in (1, 2, 130):
        return
    if status == "review_required" and code == 3:
        return
    if status != "completed" or code != 0:
        raise ValueError("Fulminate returned contradictory status and exit code.")
    path = Path(payload["output"]) if isinstance(payload.get("output"), str) else None
    if expected_output is not None and (path is None or path.absolute() != expected_output):
        raise ValueError("Fulminate did not return the requested output workbook.")
    if path is None:
        return  # Help, version and template discovery do not produce a workbook.
    if payload.get("output_validated") is True:
        if not path.is_file():
            raise ValueError("The validated output workbook is missing.")
        return
    try:
        workbook_source = importlib.import_module("fulminate.Application.processing.source_files.xlsx_workbook")
    except ModuleNotFoundError as exc:
        if exc.name not in {"fulminate", "fulminate.Application"}:
            raise
        workbook_source = importlib.import_module("Application.processing.source_files.xlsx_workbook")
    if validate_workbook := getattr(workbook_source, "validate_export_workbook", None):
        validate_workbook(path)
        return

    # Older compatible engines publish without the shared validator.
    from zipfile import ZipFile
    from openpyxl import load_workbook

    try:
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError("Workbook checksum failed.")
        workbook = load_workbook(path, read_only=True)
        try:
            if not workbook.sheetnames:
                raise ValueError("The workbook has no worksheets.")
        finally:
            workbook.close()
    except Exception as exc:
        raise ValueError("The output workbook is missing or unreadable.") from exc


def _flag_value(argv, flag):
    for at, arg in enumerate(argv):
        if arg == flag and at + 1 < len(argv):
            return argv[at + 1]
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
    return None


def validate_share_result(payload, code, expected_output, *, explicit_output=False, requested_format=None, summary_only=False):
    validate_result(payload, code, None)
    if payload.get("status") == "error":
        return
    if summary_only or "suppliers" in payload:
        suppliers = payload.get("suppliers")
        if (not summary_only or payload.get("summary_only") is not True or not isinstance(suppliers, list)
                or payload.get("supplier_count") != len(suppliers) or "messages" in payload or "output_path" in payload
                or [s.get("position") if isinstance(s, dict) else None for s in suppliers] != list(range(1, len(suppliers) + 1))):
            raise ValueError("Invalid supplier summary result.")
        return
    count = payload.get("message_count")
    if type(count) is not int or count < 0:
        raise ValueError("Invalid communication count.")
    # Engines before --format report no format; their inline limit was a message count.
    effective = payload.get("format")
    if effective not in (None, "text", "html") or (effective is not None and (effective == "html") != ("output_path" in payload)):
        raise ValueError("The communication format does not match the result.")
    if "output_path" in payload:
        path = Path(payload["output_path"]).absolute()
        if (path != expected_output or requested_format == "text" or path.suffix.lower() != ".html" or not path.is_file()
                or path.resolve().is_relative_to(SKILL_DIR) or count == 0 or "messages" in payload):
            raise ValueError("The requested HTML communication file is missing or invalid.")
    elif ((effective is None and count >= 10) or ((explicit_output or requested_format == "html") and count > 0)
          or not isinstance(payload.get("messages"), list) or len(payload["messages"]) != count
          or any(not isinstance(m, dict) or not isinstance(m.get("body"), str) for m in payload["messages"])):
        raise ValueError("Invalid inline communication result.")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    version = None
    try:
        engine, version = prepare_runtime()
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else f"Runtime setup failed ({type(exc).__name__}). Use a complete compatible skill bundle."
        print(json.dumps({"status": "error", "code": "SETUP_FAILED", "message": message}))
        return 1
    if argv[:1] == ["doctor"]:
        print(json.dumps({"status": "ready", "fulminate_version": version}))
        return 0
    match_argv = [arg for arg in argv if arg != "--json"]
    if match_argv[:2] == ["reco", "match"]:
        try:
            from fulminate.cli.reco_match import main as match_main
        except ImportError:
            print(json.dumps({"status": "error", "code": "SETUP_FAILED", "message": "Obtain a matching engine with the generic match adapter."}))
            return 1
        return match_main([*match_argv[2:], "--json"], protected_root=SKILL_DIR, version=version)
    try:
        expected_output = prepare_output(argv)
    except (OSError, ValueError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Could not create the output directory. Check file access."
        print(json.dumps({"status": "error", "code": "INPUT_ERROR", "message": message, "fulminate_version": version}))
        return 1
    try:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            try:
                code = engine(argv if "--json" in argv else [*argv, "--json"])
            except SystemExit as exc:
                code = exc.code
        payload = json.loads(buffer.getvalue())
        command = [arg for arg in argv if arg != "--json"]
        if command[:2] == ["reco", "share"] and not any(flag in argv for flag in ("--help", "-h")):
            validate_share_result(payload, code, expected_output, explicit_output=any(
                arg == "--out" or arg.startswith("--out=") for arg in argv), requested_format=_flag_value(argv, "--format"),
                summary_only="--summary-only" in argv)
        else:
            validate_result(payload, code, expected_output)
        if (command[:2] == ["reco", "purchase-2b"] and payload.get("prepared") is not True and payload.get("status") == "completed"
                and not any(flag in argv for flag in ("--help", "-h", "--version")) and not payload.get("output")):
            raise ValueError("Reconciliation returned no output workbook.")
    except KeyboardInterrupt:
        payload, code = {"status": "error", "code": "CANCELLED", "message": "Reconciliation cancelled."}, 130
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else f"Invalid execution result ({type(exc).__name__})."
        payload, code = {"status": "error", "code": "INVALID_RESULT", "message": message}, 1
    payload["fulminate_version"] = version
    print(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
