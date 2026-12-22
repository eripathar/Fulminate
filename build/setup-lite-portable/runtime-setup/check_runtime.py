"""Check the portable interpreter and installed lock before activating it."""

import importlib.metadata
import json
import pathlib
import platform
import re
import struct
import sys

version, lock, trust_check = sys.argv[1:]
if platform.python_version() != version or struct.calcsize("P") != 8 or platform.machine().lower() != "amd64":
    raise SystemExit(f"Expected x64 Python {version}")
for line in pathlib.Path(lock).read_text(encoding="utf-8-sig").splitlines():
    match = re.match(r"^([\w.-]+)==([^\s\\]+)", line)
    if match and importlib.metadata.version(match[1]) != match[2]:
        raise SystemExit(f"Installed package does not match the lock: {match[1]}")

manifest = pathlib.Path(lock).with_name("manifest.json")
setup = json.loads(manifest.read_text(encoding="utf-8-sig")) if manifest.is_file() else {}
dependency_checks = {
    "defusedxml": lambda: importlib.import_module("defusedxml"),
    "fastapi": lambda: importlib.import_module("fastapi"),
    "httpx": lambda: importlib.import_module("httpx"),
    "loguru": lambda: importlib.import_module("loguru"),
    "openpyxl": lambda: importlib.import_module("openpyxl"),
    "pandas": lambda: importlib.import_module("pandas"),
    "playwright": lambda: importlib.import_module("playwright"),
    "psutil": lambda: importlib.import_module("psutil"),
    "pydantic": lambda: importlib.import_module("pydantic"),
    "rapidfuzz": lambda: importlib.import_module("rapidfuzz"),
    "uvicorn": lambda: importlib.import_module("uvicorn"),
    "xlrd": lambda: importlib.import_module("xlrd"),
}
for module in setup.get("imports", ["fastapi", "httpx", "pandas", "playwright", "uvicorn"]):
    check = dependency_checks.get(module)
    if check is None:
        raise SystemExit("The setup manifest names an unsupported dependency.")
    check()

source = pathlib.Path(trust_check)
exec(compile(source.read_bytes(), str(source), "exec"))
