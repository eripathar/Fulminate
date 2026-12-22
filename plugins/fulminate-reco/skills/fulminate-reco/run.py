"""Operate Fulminate offline; only explicit, consented setup may install packages."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib
from importlib import metadata
import io
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


SKILL_DIR = Path(__file__).resolve().parent
MIN_PYTHON = (3, 12)


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def engine_requirement():
    match = re.search(r'^  engine-requirement: "(fulminate==[^"\s]+)"$',
                      (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8"), re.M)
    if not match:
        raise ValueError("The skill has no exact engine version. Obtain a complete skill.")
    return match.group(1)


def validate_resources(root, manifest):
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("The bundle has no resource manifest. Obtain a complete release ZIP.")
    root = root.resolve()
    for name, digest in files.items():
        relative = Path(name)
        if relative.anchor or ".." in relative.parts or "\\" in name or ":" in name:
            raise ValueError("The bundle contains an invalid resource path.")
        path = root / relative
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ValueError(f"Invalid bundle resource path: {name}")
        if not path.is_file():
            raise ValueError(f"The bundle resource is missing: {name}")
        if digest_file(path) != digest:
            raise ValueError(f"The bundle resource changed: {name}")


def bundle_manifest():
    path = SKILL_DIR / "runtime.json"
    if not path.is_file():
        if (SKILL_DIR / "wheels").exists() or (SKILL_DIR / "lib").exists():
            raise ValueError("The offline bundle manifest is missing. Obtain a complete release ZIP.")
        return None
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if "platform" not in manifest:
        return engine_wheel_manifest(manifest)
    target = "windows" if sys.platform == "win32" else "ubuntu" if sys.platform == "linux" else None
    if (manifest.get("platform") != target or target is None
            or platform.machine().lower() not in {"amd64", "x86_64"}):
        raise ValueError("This offline plugin needs its matching Windows or Linux x64 runtime.")
    if f"fulminate=={manifest['version']}" != engine_requirement():
        raise ValueError("The skill and offline bundle versions differ.")
    groups = manifest["python_wheels"]
    if set(groups) != {"3.12", "3.13"} or not all(isinstance(v, list) and v for v in groups.values()):
        raise ValueError("The bundle does not cover all supported Python versions.")
    if f"{sys.version_info.major}.{sys.version_info.minor}" not in groups:
        raise ValueError("This offline plugin supports Python 3.12 and 3.13 only.")
    expected = {f"wheels/{name}" for names in groups.values() for name in names}
    if any(not re.fullmatch(r"wheels/[A-Za-z0-9_.+-]+\.whl", name) for name in expected):
        raise ValueError("Invalid wheelhouse filename.")
    actual = {p.relative_to(SKILL_DIR).as_posix() for p in (SKILL_DIR / "wheels").iterdir()}
    if expected != actual or not expected.issubset(manifest["files"]):
        raise ValueError("The wheelhouse is incomplete or contains unexpected files.")
    if not {"run.py", "examples/sample.xlsx", "examples/sample.json"}.issubset(manifest["files"]):
        raise ValueError("The runtime manifest omits required resources.")
    validate_resources(SKILL_DIR, manifest)
    return manifest


def engine_wheel_manifest(manifest):
    """The online skill ZIP carries only the Fulminate wheel; other packages come from the index."""
    if f"fulminate=={manifest.get('version')}" != engine_requirement():
        raise ValueError("The skill and bundled engine versions differ.")
    expected = f"wheels/fulminate-{manifest['version']}-py3-none-any.whl"
    actual = {p.relative_to(SKILL_DIR).as_posix() for p in (SKILL_DIR / "wheels").iterdir()} if (SKILL_DIR / "wheels").is_dir() else set()
    if actual != {expected} or expected not in manifest.get("files", {}):
        raise ValueError("The bundled Fulminate wheel is missing or unexpected files are present.")
    if not {"run.py", "examples/sample.xlsx", "examples/sample.json"}.issubset(manifest["files"]):
        raise ValueError("The runtime manifest omits required resources.")
    validate_resources(SKILL_DIR, manifest)
    return manifest | {"engine_wheel": SKILL_DIR / expected}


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
    if name not in loaders:
        raise ImportError(f"no import mapping for {name}")
    return loaders[name]()


def prepare_runtime():
    if sys.version_info < MIN_PYTHON:
        raise ValueError("Python 3.12 or later is required.")
    expected = engine_requirement().split("==", 1)[1]
    try:
        distribution = metadata.distribution("fulminate")
    except metadata.PackageNotFoundError:
        raise ValueError(f"Fulminate {expected} is not installed in this Python environment.") from None
    if distribution.version != expected:
        raise ValueError(f"Fulminate {expected} is required; found {distribution.version}.")
    try:
        from packaging.requirements import Requirement
    except ImportError:
        raise ValueError("The Python packaging helper is missing or cannot be loaded.") from None
    # Check the engine's own metadata, not a second manually maintained dependency list.
    problems = []
    for text in distribution.requires or []:
        requirement = Requirement(text)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        name = requirement.name.replace("-", "_")
        try:
            actual = metadata.version(requirement.name)
            if actual not in requirement.specifier:
                problems.append(f"{text}: incompatible version {actual}")
                continue
            import_requirement(name)
            if name == "pydantic":
                importlib.import_module("pydantic_core")
            if name == "rapidfuzz":
                from rapidfuzz import fuzz
                fuzz.ratio("runtime", "runtime")
        except metadata.PackageNotFoundError:
            problems.append(f"{text}: not installed")
        except Exception as exc:
            problems.append(f"{text}: cannot load ({type(exc).__name__}: {exc})")
    if problems:
        raise ValueError("; ".join(problems))
    engine = importlib.import_module("fulminate.__main__")
    if not Path(engine.__file__).resolve().is_relative_to(Path(distribution.locate_file("fulminate")).resolve()):
        raise ValueError("The executing engine does not belong to the selected installation.")
    return engine.main, distribution.version


def runtime_cache():
    default = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) if sys.platform == "win32" else Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    root = Path(os.environ.get("FULMINATE_SKILL_CACHE_DIR", default / "fulminate/skills")).expanduser().resolve()
    if root.is_relative_to(SKILL_DIR):
        raise ValueError("Choose a writable runtime cache outside the skill folder.")
    manifest = SKILL_DIR / "runtime.json"
    identity = "|".join((str(SKILL_DIR), engine_requirement(), sys.platform, platform.machine(),
                         sys.implementation.cache_tag, digest_file(manifest) if manifest.is_file() else digest_file(Path(__file__))))
    cache = root / hashlib.sha256(identity.encode()).hexdigest()[:24]
    if cache.is_relative_to(SKILL_DIR) or SKILL_DIR.is_relative_to(cache):
        raise ValueError("Choose a runtime cache outside the skill folder.")
    return cache


def cached_runtime(cache):
    try:
        ready = json.loads((cache / "ready.json").read_text(encoding="utf-8"))
        name = ready["directory"]
        if not re.fullmatch(r"env-[A-Za-z0-9_]+", name):
            return None, None
        directory = cache / name
        if directory.is_symlink() or not directory.resolve().is_relative_to(cache.resolve()):
            return None, None
        python = environment_python(directory)
        return (python, ready.get("wheel_sha256")) if python.is_file() else (None, None)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def environment_python(directory):
    return directory / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def clean_env(*, offline=False):
    env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    for name in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    if offline:
        env = {k: v for k, v in env.items() if not k.upper().startswith("PIP_")}
        env["PIP_CONFIG_FILE"] = os.devnull
    return env


def run_child(python, argv, *, capture=False):
    return subprocess.run([str(python), "-B", "-s", "-P", str(SKILL_DIR / "run.py"), *argv],
                          env=clean_env(), text=True, encoding="utf-8", errors="replace", capture_output=capture)


def command(*argv):
    """The exact command an agent should run next."""
    parts = [sys.executable, str(SKILL_DIR / "run.py"), *argv]
    return subprocess.list2cmdline(parts) if os.name == "nt" else shlex.join(parts)


def run_logged(step, arguments, env, log):
    # Installer output goes to a log so callers that merge stderr do not see false errors.
    with log.open("a", encoding="utf-8") as stream:
        stream.write(f"\n## {step}\n")
        stream.flush()
        result = subprocess.run(arguments, env=env, stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-12:]
        raise ValueError(f"{step} failed. Full log: {log}. Last lines: " + " | ".join(tail))


class EngineNotPublished(ValueError):
    """The Fulminate engine is not on PyPI yet, so an online skill cannot download it."""


def engine_not_found(log):
    text = log.read_text(encoding="utf-8", errors="replace")
    return re.search(r"(No matching distribution found for|Could not find a version that satisfies "
                     r"the requirement) fulminate(?![\w.-])", text, re.IGNORECASE) is not None


def same_runtime(python):
    # Do not compare resolved executables: on Unix a venv's python may be a symlink.
    return python is not None and python.parent.parent.resolve() == Path(sys.prefix).resolve()


def setup(cache, manifest, argv):
    parser = argparse.ArgumentParser(prog="run.py setup", exit_on_error=False)
    parser.add_argument("--consent", action="store_true")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--json", action="store_true")
    with redirect_stdout(io.StringIO()) as help_text, redirect_stderr(io.StringIO()):
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            print_help = help_text.getvalue()
            args = None
            help_code = exc.code
    if args is None:
        if help_code:
            raise ValueError("Use setup --help for valid setup arguments.")
        return {"status": "completed", "help": print_help}, 0
    requirement = engine_requirement()
    version = requirement.split("==", 1)[1]
    engine_wheel = manifest.pop("engine_wheel", None) if manifest else None
    if engine_wheel:
        manifest = None  # Online skill: only the Fulminate wheel is bundled.
    if (manifest or engine_wheel) and args.wheel:
        raise ValueError("This bundle uses only its included wheels; omit --wheel.")
    local_wheel = engine_wheel or (args.wheel.resolve() if args.wheel else None)
    if local_wheel and (not local_wheel.is_file() or local_wheel.name != f"fulminate-{version}-py3-none-any.whl"):
        raise ValueError(f"Supply the existing Fulminate {version} wheel.")
    wheel_hash = digest_file(local_wheel) if local_wheel else None
    cached, cached_hash = cached_runtime(cache)
    if cached and (not local_wheel or wheel_hash == cached_hash):
        if not same_runtime(cached):
            result = run_child(cached, ["doctor", "--json"], capture=True)
            if result.returncode == 0:
                return {**json.loads(result.stdout), "python": str(cached), "reused": True}, 0
        else:
            try:
                _, actual = prepare_runtime()
                return {"status": "ready", "fulminate_version": actual, "python": str(cached), "reused": True}, 0
            except Exception:
                pass
    if not args.wheel and not cached:
        try:
            _, actual = prepare_runtime()
            return {"status": "ready", "fulminate_version": actual, "python": sys.executable, "reused": True}, 0
        except Exception:
            pass
    source = ("bundled_wheels" if manifest else "bundled_engine_wheel" if engine_wheel
              else "local_wheel" if local_wheel else "pypi")
    message = ("May I set up Fulminate using the included wheels? No internet is needed." if manifest else
               "May I set up Fulminate in a private Python environment using the included Fulminate wheel? "
               "Its other required packages may be downloaded." if engine_wheel else
               "May I set up Fulminate in a private Python environment? Missing packages may be downloaded.")
    if manifest:
        py = f"{sys.version_info.major}.{sys.version_info.minor}"
        if py not in manifest["python_wheels"]:
            raise ValueError("The offline plugin supports Python 3.12 and 3.13 only.")
        selected = [str(SKILL_DIR / "wheels" / name) for name in manifest["python_wheels"][py]]
        packages = ["--no-index", "--no-deps", "--find-links", str(SKILL_DIR / "wheels"), *selected]
    else:
        packages = [str(local_wheel) if local_wheel else requirement, "packaging"]
    if not args.consent:
        return {"status": "setup_required", "code": "SETUP_REQUIRED", "message": message, "user_message": message,
                "next_step": "Ask the user. Only after they agree, run: " + command("setup", "--consent", "--json"),
                "source": source, "fulminate_version": version}, 3
    cache.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="env-", dir=cache))
    python = environment_python(directory)
    log = cache / "setup.log"
    log.write_text("", encoding="utf-8")
    try:
        # Create a private environment; never mutate system Python or download pip itself.
        env = clean_env(offline=bool(manifest))
        run_logged("Create the private environment", [sys.executable, "-m", "venv", str(directory)], env, log)
        try:
            run_logged("Install packages", [str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check",
                                            "--no-input", "--no-cache-dir", "--only-binary=:all:", *packages], env, log)
        except ValueError as exc:
            if source == "pypi" and engine_not_found(log):
                raise EngineNotPublished(
                    f"Fulminate {version} is not published on PyPI yet, so this skill cannot download it. Use the "
                    "release skill ZIP (it includes the Fulminate wheel) or an offline plugin ZIP, or supply a "
                    f"Fulminate {version} wheel with setup --consent --wheel PATH.") from exc
            raise
        run_logged("Check installed packages", [str(python), "-I", "-m", "pip", "check"], env, log)
        # A temporary candidate does not become the active runtime until its checks pass.
        result = run_child(python, ["doctor", "--json"], capture=True)
        if result.returncode:
            raise ValueError(f"The installed runtime did not pass doctor: {result.stdout.strip()}")
        ready = json.loads(result.stdout)
        if ready.get("status") != "ready" or ready.get("fulminate_version") != version:
            raise ValueError("The installed runtime returned an invalid readiness result.")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache, delete=False) as stream:
            json.dump({"directory": directory.name, "wheel_sha256": wheel_hash}, stream)
            record = Path(stream.name)
        os.replace(record, cache / "ready.json")
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return {**ready, "python": str(python), "source": source, "reused": False, "setup_log": str(log),
            "next_step": "Setup is complete. Run: " + command("selftest", "--json")}, 0


def setup_error(exc):
    payload = {"status": "error", "code": "SETUP_FAILED",
            "message": "Fulminate is not ready. Check the setup details and run setup --json for the next step.",
            "details": {"reason": str(exc) or type(exc).__name__, "exception": type(exc).__name__}}
    if isinstance(exc, EngineNotPublished):
        payload.update(code="ENGINE_NOT_PUBLISHED", message=str(exc), user_message=str(exc),
                       next_step="Tell the user. Do not retry setup from PyPI; ask for the release skill or plugin "
                                 "ZIP, or for a Fulminate wheel to pass with setup --consent --wheel PATH.")
    return payload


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


def selftest(version):
    """Exercise the normal purchase workflow using only the bundled fictional data."""
    examples = SKILL_DIR / "examples"
    # Do not apply fictional approvals to a substituted user register.
    expected_inputs = {'sample.xlsx': 'f711dc3ceac654df2972bbce47292c345138cbb46ffd75bea8ef0b42fba31dac', 'sample.json': '4ed32f8f77ecfb8afe11ad2a84ac408b1e94c399463718733260a0a1a51d4f3e'}
    if any(digest_file(examples / name) != digest for name, digest in expected_inputs.items()):
        raise ValueError("The fictional example files were changed. Reinstall the skill before selftest.")
    with tempfile.TemporaryDirectory(prefix="fulminate-selftest-") as temporary:
        root = Path(temporary)
        output = root / "reconciliation.xlsx"
        command = ["reco", "purchase-2b", "--period", "042025", "--workbook", str(examples / "sample.xlsx"),
                   "--two-b", str(examples / "sample.json"), "--out", str(output), "--json"]
        result = run_child(sys.executable, command, capture=True)
        payload = json.loads(result.stdout)
        if result.returncode == 3 and set(payload.get("questions", {})) == {"company_identity", "negative"}:
            # Only the fixed, fictional example is pre-approved for this confirmation.
            template = payload["answer_template"]
            template["answers"].update(company_identity={"action": "confirm"}, negative={"action": "skip"})
            answers = root / "answers.json"
            answers.write_text(json.dumps(template), encoding="utf-8")
            result = run_child(sys.executable, [*command, "--answers", str(answers)], capture=True)
            payload = json.loads(result.stdout)
        if result.returncode or payload.get("status") != "completed" or not output.is_file():
            raise ValueError(f"Example reconciliation did not complete: {payload.get('code', payload.get('status'))}")
        expected = {"Exact": 2, "Strong": 0, "Probable": 0, "Mismatch": 1,
                    "in books, not in 2B": 1, "in 2B, not in books": 1, "matched_rows": 2}
        totals = payload["audit"]["totals"]
        if payload["summary"] != expected or (totals["books_effective_tax"], totals["two_b_source_tax"]) != ("225.00", "279.00"):
            raise ValueError(f"The fictional result differs from the expected counts or tax totals: {payload['summary']}")
        from openpyxl import load_workbook
        workbook = load_workbook(output, read_only=True)
        try:
            if len(workbook.sheetnames) != 7 or "full_reco" not in workbook.sheetnames:
                raise ValueError("The example workbook is missing expected sheets.")
        finally:
            workbook.close()
        return {"status": "completed", "selftest": "passed", "fulminate_version": version,
                "summary": expected, "books_gst": "225.00", "two_b_gst": "279.00"}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        # Pipes on Windows default to the ANSI code page, which cannot print every name or the rupee sign.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    version = None
    try:
        if sys.version_info < MIN_PYTHON:
            raise ValueError("Python 3.12 or later is required.")
        manifest = bundle_manifest()
        cache = runtime_cache()
        if argv[:1] == ["setup"]:
            payload, code = setup(cache, manifest, argv[1:])
            print(json.dumps(payload))
            return code
        cached, _ = cached_runtime(cache)
        # The candidate doctor must check its own environment, not a previously cached one.
        if cached and not same_runtime(cached) and Path(sys.prefix).parent.resolve() != cache.resolve():
            return run_child(cached, argv).returncode
        try:
            engine, version = prepare_runtime()
        except ValueError:
            if cached or Path(sys.prefix).parent.resolve() == cache.resolve():
                raise
            # Not set up yet: return the consent step (exit 3), not a failure.
            payload, code = setup(cache, manifest, ["--json"])
            if code != 3:
                raise
            print(json.dumps(payload))
            return code
    except KeyboardInterrupt:
        print(json.dumps({"status": "error", "code": "CANCELLED", "message": "Setup cancelled."}))
        return 130
    except Exception as exc:
        print(json.dumps(setup_error(exc)))
        return 1
    if argv[:1] == ["selftest"]:
        if any(arg != "--json" for arg in argv[1:]):
            print(json.dumps({"status": "error", "code": "INVALID_ARGUMENTS", "message": "Use selftest --json."}))
            return 2
        try:
            print(json.dumps(selftest(version)))
            return 0
        except Exception as exc:
            print(json.dumps({"status": "error", "code": "SELFTEST_FAILED", "message": "The example reconciliation did not pass.",
                              "details": {"reason": str(exc)}, "fulminate_version": version}))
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
