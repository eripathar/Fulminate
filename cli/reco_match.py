"""Opt-in canonical JSON interface to Algo V2; no application workflow changes."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from contextlib import redirect_stderr
import io

from Application.processing.algo.v2 import ReconcileRequest, normalize_invoice_no, reconcile
from Application.processing.algo.v2.defaults import DOC_TYPES
from Application.processing.algo.v2.progress import RecoMemorySafetyError
from pydantic.json_schema import GenerateJsonSchema
from Application.processing.source_files.xlsx_workbook import publish_new_workbook

# Descriptive copy of RecoRow's inline supply_type check, which has no shared constant; the engine still validates.
SUPPLY_TYPES = ("interstate", "intrastate", "unknown")


class _JsonSchema(GenerateJsonSchema):
    def callable_schema(self, schema):
        # Python-only callbacks cannot be supplied by JSON callers.
        return {"type": "null"}


def _schema(model) -> dict:
    schema = model.model_json_schema(schema_generator=_JsonSchema)
    for definition in schema.get("$defs", {}).values():
        properties = definition.get("properties", {})
        for name, values in (("doc_type", DOC_TYPES), ("supply_type", SUPPLY_TYPES)):
            if name in properties:
                properties[name]["enum"] = list(values)
    return schema


def _read_request(path: Path) -> ReconcileRequest:
    request = ReconcileRequest.model_validate_json(path.read_bytes())
    for dataset in request.datasets:
        for row in dataset.rows:
            # Reuse the engine's own identifier normalization and configured flags.
            row.invoice_no_norm, _ = normalize_invoice_no(
                row.invoice_no_raw, strip_leading_zeros=request.config.strip_leading_zeros,
                strip_fy_suffix=request.config.strip_fy_suffix,
            )
            for value in (row.taxable_value, row.igst, row.cgst, row.sgst, row.cess,
                          row.combined_tax_override, row.declared_invoice_value):
                if value is not None and not math.isfinite(value):
                    raise ValueError("Non-finite monetary value; correct the source mapping.")
    for name, value in request.config:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"Non-finite configuration value: {name}")
    return request


def main(argv=None, *, protected_root: Path | None = None, version: str | None = None):
    def emit(payload):
        if version is not None:
            payload["fulminate_version"] = version
        print(json.dumps(payload, ensure_ascii=True, allow_nan=False))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sparse", action="store_true", help="Opt in to the existing sparse-register candidate helper (review only).")
    parser.add_argument("--schema", action="store_true", help="Return the canonical input JSON schema.")
    parser.add_argument("--input", type=Path, help="Validated ReconcileRequest JSON prepared from source files.")
    parser.add_argument("--out", type=Path, help="New result JSON file (never overwrite).")
    parser.add_argument("--json", action="store_true", help="JSON status is always returned.")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress on stderr.")
    try:
        try:
            with redirect_stdout(io.StringIO()) as help_text, redirect_stderr(io.StringIO()):
                args = parser.parse_args(argv)
        except SystemExit as exc:
            emit({"status": "completed", "help": help_text.getvalue()} if exc.code == 0 else
                 {"status": "error", "code": "INVALID_ARGUMENTS", "message": "Run reco match --help."})
            return exc.code
        if args.sparse:
            from cli.reco_match_sparse import SparseRequest, sparse_candidates
        if args.schema:
            if args.input or args.out:
                raise ValueError("Use --schema alone, or supply --input and --out.")
            payload = {"status": "completed", "schema": _schema(SparseRequest if args.sparse else ReconcileRequest)}
        else:
            if args.input is None or args.out is None or args.out.suffix.lower() != ".json":
                raise ValueError("Supply --input and a fresh --out FILE.json.")
            output = args.out.absolute()
            if output.resolve() == args.input.resolve() or output.exists() or output.is_symlink():
                raise ValueError("Output already exists or is the input; choose a fresh path.")
            if protected_root and output.resolve().is_relative_to(protected_root.resolve()):
                raise ValueError("Choose an output outside the installed skill.")
            with redirect_stdout(sys.stderr):
                if args.sparse:
                    result = sparse_candidates(SparseRequest.model_validate_json(args.input.read_bytes()))
                    content = json.dumps(result, ensure_ascii=True, allow_nan=False)
                else:
                    result = reconcile(_read_request(args.input), progress_callback=None if args.quiet else lambda message: print(message, file=sys.stderr))
                    content = result.model_dump_json(indent=None)
            # Use the existing no-overwrite publication helper (it publishes any staged file).
            output.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".fulminate-match-", dir=output.parent) as staging:
                staged = Path(staging) / output.name
                staged.write_text(content, encoding="utf-8")
                publish_new_workbook(staged, output)
            if args.sparse:
                emit({"status": "review_required", "output": str(output), "mode": "sparse_candidates",
                      "candidate_count": len(result["candidate_pairs"]), "ambiguous_count": len(result["ambiguous"])})
                return 3
            payload = {"status": "completed", "output": str(output), "counts": result.counts.model_dump(mode="json"),
                       "anchor_dataset_id": result.meta.anchor_dataset_id}
        emit(payload)
        return 0
    except KeyboardInterrupt:
        emit({"status": "error", "code": "CANCELLED", "message": "Cancelled."})
        return 130
    except (RecoMemorySafetyError, MemoryError) as exc:
        # Same convention as Purchase-2B: the engine's message is actionable and holds no source data.
        payload = {"status": "error", "code": "MEMORY_SAFETY_STOP",
                   "message": str(exc) or "Reconciliation stopped because there was insufficient memory."}
        if reason := getattr(exc, "reason", None):
            payload["reason"] = reason
        emit(payload)
        return 1
    except (ValueError, OSError) as exc:
        # Avoid returning raw source records in validation messages.
        from pydantic import ValidationError
        message = str(exc) if not isinstance(exc, ValidationError) else "; ".join(
            ".".join(map(str, e["loc"])) + ": " + e["msg"] for e in exc.errors(include_input=False, include_url=False)
        )
        emit({"status": "error", "code": "INPUT_ERROR", "message": message})
        return 1
    except Exception as exc:
        emit({"status": "error", "code": "ENGINE_ERROR", "message": type(exc).__name__})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
