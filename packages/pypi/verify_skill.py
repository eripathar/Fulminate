"""Smoke-test the exact portable archive outside the checkout using synthetic data."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_skill
from verify_installation import write_company_confirmation


def workbook_rows(python, path):
    script = (
        "import json,sys; from openpyxl import load_workbook; "
        "w=load_workbook(sys.argv[1],read_only=True,data_only=True); "
        "print(json.dumps({s.title:list(s.values) for s in w},default=str)); w.close()"
    )
    return json.loads(subprocess.check_output([str(python), "-I", "-B", "-c", script, str(path)], text=True))


def reconciliation_totals(payload):
    assert payload["status"] == "completed", payload
    counts = payload["summary"]
    assert counts["Exact"] == counts["matched_rows"] == 1, counts
    assert all(value == 0 for status, value in counts.items() if status not in {"Exact", "matched_rows"}), counts
    totals = payload["audit"]["totals"]
    tax = (totals["books_effective_tax"], totals["two_b_source_tax"])
    assert tax == ("18.00", "18.00"), tax
    return counts, tax


def verify(archive, wheel, python, wheel_python, *, installed_runtime_only=False):
    report = build_skill.validate_archive(archive, wheel)
    original_hash = build_skill.digest_file(archive)
    with TemporaryDirectory(prefix="fulminate-skill-smoke-") as temporary:
        # Windows TEMP can be an 8.3 short path (e.g. RUNNER~1); run.py reports resolved paths.
        root = Path(temporary).resolve()
        with ZipFile(archive) as bundle:
            bundle.extractall(root)
        skill = root / report["skill_path"]
        source_hashes = {p: hashlib.sha256(p.read_bytes()).digest() for p in skill.rglob("*") if p.is_file()}
        inputs = root / "inputs with spaces-\u0ba4"
        inputs.mkdir()
        books, returns = inputs / "books.csv", inputs / "2b.json"
        row = {"Supplier GSTIN": "33ZZZCY0000Z1Z9", "Supplier name": "Example supplier",
               "Invoice number": "INV001", "Invoice Date": "01-04-2025", "Invoice Value": 118,
               "Taxable value": 100, "IGST": 0, "CGST": 9, "SGST": 9, "Cess": 0,
               "Document type": "B2B"}

        def write_books():
            with books.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=row)
                writer.writeheader()
                writer.writerow(row)

        write_books()
        return_data = {"data": {"gstin": "33ZZZCZ0000Z1Z8", "rtnprd": "042025",
            "docdata": {"b2b": [{"ctin": row["Supplier GSTIN"], "trdnm": row["Supplier name"], "inv": [{
                "inum": "INV001", "dt": "01-04-2025", "val": 118, "typ": "R", "rev": "N", "itc": "Y",
                "items": [{"txval": 100, "igst": 0, "cgst": 9, "sgst": 9, "cess": 0}]}]}]}}}
        returns.write_text(json.dumps(return_data), encoding="utf-8")
        base = ["reco", "purchase-2b", "--period", "042025", "--workbook", str(books), "--two-b", str(returns)]
        env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                   FULMINATE_SKILL_CACHE_DIR=str(root / "runtime-cache"))
        if report.get("platform"):
            # Fail any attempted HTTP download. Linux CI also runs in a network namespace.
            env.update(HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
                       ALL_PROXY="http://127.0.0.1:9", NO_PROXY="", PIP_INDEX_URL="http://127.0.0.1:9/simple",
                       PIP_EXTRA_INDEX_URL="http://127.0.0.1:9/simple")
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)

        def run(arguments, expected, seed="1"):
            result = subprocess.run([str(python), "-s", "-B", str(skill / "run.py"), *arguments, "--json"],
                                    cwd=root, env=dict(env, PYTHONHASHSEED=seed), capture_output=True, text=True,
                                    timeout=600)
            try:
                payload = json.loads(result.stdout)
            except ValueError as exc:
                raise AssertionError(f"Invalid JSON: {result.stdout}\n{result.stderr}") from exc
            if result.returncode != expected:
                raise AssertionError(f"Expected exit {expected}, got {result.returncode}: {payload}\n{result.stderr}")
            if payload.get("code") != "SETUP_FAILED":
                assert payload["fulminate_version"] == report["version"], payload
            return payload

        if installed_runtime_only:
            assert not report.get("platform"), "Local installed-runtime mode is only for lightweight skills."
            runtime = python
            assert run(["doctor"], 0)["status"] == "ready"
            assert run(["setup"], 0)["reused"] is True
        else:
            # Before setup, any command returns the consent step rather than a failure.
            before = run(["doctor"], 3)
            assert before["status"] == "setup_required" and before["user_message"], before
            assert "setup --consent --json" in before["next_step"], before
            # Both ZIPs carry the Fulminate wheel, so neither accepts --wheel.
            setup_args = ["setup"]
            assert run([*setup_args, "--wheel", str(wheel)], 1)["code"] == "SETUP_FAILED"
            required = run(setup_args, 3)
            assert required["status"] == "setup_required"
            assert required["source"] == ("bundled_wheels" if report.get("platform") else "bundled_engine_wheel")
            assert not (root / "runtime-cache").exists(), "Setup must not write before consent."
            ready = run([*setup_args, "--consent"], 0)
            assert ready["status"] == "ready" and ready["reused"] is False
            assert Path(ready["setup_log"]).is_file() and "selftest --json" in ready["next_step"], ready
            runtime = Path(ready["python"])
            assert runtime.is_file() and runtime.is_relative_to(root / "runtime-cache")
            assert run(["setup"], 0)["python"] == str(runtime)
            assert run(setup_args, 0)["reused"] is True
            assert run(["doctor"], 0)["status"] == "ready"
        assert run(["selftest"], 0)["selftest"] == "passed"
        metadata = skill / "agents/openai.yaml"
        original_metadata = metadata.read_bytes()
        try:
            metadata.write_text('interface:\n  display_name: "Rewritten by installer"\n', encoding="utf-8")
            assert run(["doctor"], 0)["status"] == "ready"
        finally:
            metadata.write_bytes(original_metadata)

        # Both ZIPs carry the hashed Fulminate wheel.
        engine_name = f"wheels/{wheel.name}"
        engine = skill / engine_name
        original_engine = engine.read_bytes()
        try:
            engine.write_bytes(original_engine + b"\n# modified\n")
            changed = run(["doctor"], 1)
            assert changed["status"] == "error" and changed["code"] == "SETUP_FAILED", changed
            assert f"changed: {engine_name}" in changed["details"]["reason"], changed
            engine.unlink()
            missing = run(["doctor"], 1)
            assert missing["status"] == "error" and missing["code"] == "SETUP_FAILED", missing
            assert ("wheelhouse is incomplete" if report.get("platform") else "wheel is missing") in missing["details"]["reason"], missing
        finally:
            engine.write_bytes(original_engine)

        # Exercise the generic JSON adapter, not just its help/schema.
        generic_input, generic_output = root / "generic.json", root / "generic-result.json"
        generic_row = {"row_id": "1", "gstin": row["Supplier GSTIN"], "invoice_no_raw": "INV001",
                       "invoice_no_norm": "", "invoice_date": "2025-04-01", "doc_type": "INV",
                       "original_inv_ref": "", "taxable_value": 100, "igst": 0, "cgst": 9,
                       "sgst": 9, "cess": 0, "supply_type": "intrastate", "declared_invoice_value": 118}
        generic_input.write_text(json.dumps({"datasets": [{"dataset_id": "books", "role": "anchor", "rows": [generic_row]},
            {"dataset_id": "2b", "role": "satellite", "rows": [generic_row | {"row_id": "2"}]}],
            "config": {"anchor_dataset_id": "books"}}), encoding="utf-8")
        assert "schema" in run(["reco", "match", "--schema"], 0)
        generic = run(["reco", "match", "--input", str(generic_input), "--out", str(generic_output)], 0)
        assert generic["counts"]["by_tier"]["Exact"] == 1, generic
        assert len(json.loads(generic_output.read_text(encoding="utf-8"))["matched_pairs"]) == 1

        skill_output = root / "skill-parity.xlsx"
        parity_command = [*base, "--out", str(skill_output)]
        company_args = write_company_confirmation(run(parity_command, 3), root / "company.json")
        skill_result = run([*parity_command, *company_args], 0)
        executable = "fulminate.exe" if sys.platform == "win32" else "fulminate"
        launcher = str(wheel_python.with_name(executable))
        wheel_version = subprocess.check_output([launcher, "--version"], cwd=root, env=env, text=True, timeout=120)
        assert wheel_version.strip() == f"fulminate {report['version']}", wheel_version
        wheel_output = root / "wheel-parity.xlsx"
        wheel_result = json.loads(subprocess.check_output(
            [launcher, *base, "--out", str(wheel_output), *company_args, "--json"], cwd=root, env=env, text=True, timeout=120,
        ))
        assert skill_output.is_file() and wheel_output.is_file()
        assert reconciliation_totals(skill_result) == reconciliation_totals(wheel_result)

        # Several unmatched rows exercise the sort-key tie that previously varied by hash seed.
        suppliers = return_data["data"]["docdata"]["b2b"]
        invoice = suppliers[0]["inv"][0]
        suppliers.append({"ctin": "29ZZZCX0000Z1ZZ", "trdnm": "Other supplier",
                          "inv": [invoice | {"inum": f"UNMATCHED-{i}"} for i in range(3)]})
        returns.write_text(json.dumps(return_data), encoding="utf-8")
        assert "help" in run(["reco", "purchase-2b", "--help"], 0)
        assert "version" in run(["--version"], 0)
        assert run(["reco", "purchase-2b"], 2)["code"] == "INVALID_ARGUMENTS"
        output = root / "new directory-\u0ba4" / "result.xlsx"
        command = [*base, "--out", str(output)]
        company_args = write_company_confirmation(run(command, 3), root / "company.json")
        result = run([*command, *company_args], 0)
        assert result["status"] == "completed" and result["summary"]["Exact"] == 1
        # Share uses the exported workbook, not recalculated source data.
        share = run(["reco", "share", "--workbook", str(output), "--recipient", "client",
                     "--finding", "two_b_only", "--format", "text"], 0)
        assert share["message_count"] == 1 and share["messages"][0]["count"] == 3, share
        assert share["messages"][0]["gst_total"] == "\u20b954.00", share
        html = root / "share.html"
        share = run(["reco", "share", "--workbook", str(output), "--recipient", "client",
                     "--finding", "two_b_only", "--format", "html", "--out", str(html)], 0)
        assert share["format"] == "html" and html.is_file(), share
        expected_rows = workbook_rows(runtime, output)
        assert len(expected_rows) == 7
        digest = hashlib.sha256(output.read_bytes()).digest()
        assert run([*base, "--out", str(output)], 1)["code"] == "INPUT_ERROR"
        assert hashlib.sha256(output.read_bytes()).digest() == digest
        for seed in ("2", "3"):
            other = root / f"seed-{seed}.xlsx"
            run([*base, "--out", str(other), *company_args], 0, seed=seed)
            assert workbook_rows(runtime, other) == expected_rows
        missing = [*base]
        missing[missing.index("--workbook") + 1] = str(root / "missing.csv")
        assert run([*missing, "--out", str(root / "missing.xlsx")], 1)["status"] == "error"
        for kind in ("purchase", "sales", "random"):
            template = root / "templates" / f"{kind}.xlsx"
            assert run(["template", kind, "--out", str(template)], 0)["output"] == str(template)
            assert workbook_rows(runtime, template)

        # Review must remain explicit, survive an invalid decision, and reject stale inputs.
        row["Invoice Value"] = ""
        write_books()
        reviewed_output = root / "reviewed.xlsx"
        command = [*base, "--period", "052025", "--out", str(reviewed_output)]
        review = run(command, 3)
        assert not reviewed_output.exists()
        template = review["answer_template"]
        template["answers"]["company_identity"] = {"action": "confirm"}
        template["answers"]["missing_periods"] = {"action": "continue_partial"}
        answers = root / "answers.json"
        answers.write_text(json.dumps(template), encoding="utf-8")
        review = run([*command, "--answers", str(answers)], 3)
        assert review["answer_template"]["answers"]["missing_periods"] == {"action": "continue_partial"}
        template = review["answer_template"]
        template["answers"]["missing_invoice_value"] = {"action": "invalid"}
        answers.write_text(json.dumps(template), encoding="utf-8")
        review = run([*command, "--answers", str(answers)], 3)
        assert review["answer_errors"] and not reviewed_output.exists()
        template = review["answer_template"]
        template["answers"]["missing_invoice_value"] = review["questions"]["missing_invoice_value"]["answer_examples"]["compute_all"]
        answers.write_text(json.dumps(template), encoding="utf-8")
        assert run([*command, "--answers", str(answers)], 0)["status"] == "completed"
        row["Taxable value"] = 101
        write_books()
        stale_command = command[:-2] + ["--out", str(root / "stale.xlsx"), "--answers", str(answers)]
        assert run(stale_command, 1)["status"] == "error"
        assert not (root / "stale.xlsx").exists()

        assert set(p for p in skill.rglob("*") if p.is_file()) == set(source_hashes)
        assert all(hashlib.sha256(p.read_bytes()).digest() == digest for p, digest in source_hashes.items())
    assert build_skill.digest_file(archive) == original_hash
    return report | {"smoke": "passed", "wheel_parity": True, "exact_matches": 1,
                     "books_gst": "18.00", "two_b_gst": "18.00", "sha256": original_hash,
                     "setup_tested": not installed_runtime_only, "selftest": "passed", "share": "passed", "generic_match": "passed"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--wheel-python", type=Path, required=True)
    parser.add_argument("--installed-runtime-only", action="store_true", help="Local smoke only; not release verification.")
    args = parser.parse_args()
    # A venv's Python may be a symlink to the base interpreter. Keep the venv path.
    print(json.dumps(verify(args.archive.resolve(), args.wheel.resolve(),
                            args.python.absolute(), args.wheel_python.absolute(),
                            installed_runtime_only=args.installed_runtime_only)))
