"""Smoke-test an installed Fulminate wheel or sdist with synthetic inputs."""
import csv
import json
import subprocess
import sys
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


def _inputs(tmp_path, *, invoice_value=1180):
    books, return_file, output = (tmp_path / name for name in ("books.csv", "2b.json", "out.xlsx"))
    row = {
        "Supplier GSTIN": "33ZZZCY0000Z1Z9", "Supplier name": "Example supplier",
        "Invoice number": "INV001", "Invoice Date": "01-04-2025", "Invoice Value": invoice_value,
        "Taxable value": 1000, "IGST": 0, "CGST": 90, "SGST": 90, "Cess": 0,
        "Document type": "B2B",
    }
    with books.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=row)
        writer.writeheader()
        writer.writerow(row)
    return_file.write_text(json.dumps({
        "data": {
            "gstin": "33ZZZCZ0000Z1Z8", "rtnprd": "042025",
            "docdata": {"b2b": [{
                "ctin": row["Supplier GSTIN"], "trdnm": row["Supplier name"], "inv": [{
                    "inum": "INV001", "dt": "01-04-2025", "val": 1180, "typ": "R", "rev": "N", "itc": "Y",
                    "items": [{"txval": 1000, "igst": 0, "cgst": 90, "sgst": 90, "cess": 0}],
                }],
            }]},
        },
    }), encoding="utf-8")
    return books, output, [
        "reco", "purchase-2b", "--period", "042025", "--workbook", str(books),
        "--two-b", str(return_file), "--out", str(output), "--json",
    ]


def _write_register(path, rows, *, sheet_name="Register"):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    workbook.close()


def write_company_confirmation(review, answer_file):
    assert "company_identity" in review["questions"], review
    template = review["answer_template"]
    template["answers"]["company_identity"] = {"action": "confirm"}
    answer_file.write_text(json.dumps(template), encoding="utf-8")
    return ["--answers", str(answer_file)]


def _with_company_confirmation(command, fixture):
    review = subprocess.run(command, cwd=fixture, capture_output=True, text=True)
    assert review.returncode == 3, review.stderr or review.stdout
    return [*command, *write_company_confirmation(json.loads(review.stdout), fixture / "company-confirmation.json")]


def _verify_installed_excel_review(module, fixture):
    from openpyxl import load_workbook

    csv_input, output, arguments = _inputs(fixture, invoice_value="")
    excel_input = fixture / "register.xlsx"
    with csv_input.open(newline="") as stream:
        headers, row = csv.reader(stream)
    columns = {name: position for position, name in enumerate(headers, start=1)}
    headers[2] = "Custom invoice reference"
    _write_register(excel_input, (headers, row))
    mapping = fixture / "mapping.json"
    mapping.write_text(json.dumps(columns), encoding="utf-8")
    arguments[arguments.index("--workbook") + 1] = str(excel_input)
    arguments.extend(("--sheet", "Register", "--mapping", str(mapping), "--period", "052025"))
    review = subprocess.run([*module, *arguments], capture_output=True, text=True)
    assert review.returncode == 3 and not output.exists(), review.stderr or review.stdout
    result = json.loads(review.stdout)
    assert set(result["questions"]) == {"company_identity", "missing_invoice_value", "missing_periods"}
    template = result["answer_template"]
    template["answers"].update(
        company_identity={"action": "confirm"},
        missing_invoice_value=result["questions"]["missing_invoice_value"]["answer_examples"]["compute_all"],
        missing_periods={"action": "continue_partial"},
    )
    answers = fixture / "answers.json"
    answers.write_text(json.dumps(template), encoding="utf-8")
    resumed = subprocess.check_output([*module, *arguments, "--answers", str(answers)], text=True)
    assert json.loads(resumed)["summary"]["Exact"] == 1
    workbook = load_workbook(output, read_only=True)
    try:
        assert workbook["Coverage"]["A3"].value == "052025"
    finally:
        workbook.close()


def _verify_installed_tally(module, fixture):
    from openpyxl import load_workbook

    _, output, arguments = _inputs(fixture)
    books, notes = fixture / "tally.xlsx", fixture / "credit-notes.xlsx"
    preamble = (["GSTR-2B Reconciliation - Voucher Register"], ["1-Apr-25 to 30-Apr-25"], ["33ZZZCZ0000Z1Z8"])
    headers = [
        "Date", "Particulars", "Vch Type", "Vch No.", "Doc No.", "Doc Date", "Party GSTIN/UIN",
        "Taxable Amount", "IGST", "CGST", "SGST", "Cess", "Invoice Amount",
    ]
    sale = ["01-04-2025", "Example supplier", "Purchase", 1, "INV001", "01-04-2025", "33ZZZCY0000Z1Z9",
            1000, 0, 90, 90, 0, 1180]
    credit = ["02-04-2025", "Example supplier", "Credit Note", 2, "CN001", "02-04-2025", "33ZZZCY0000Z1Z9",
              -100, 0, -9, -9, 0, -118, "Credit Note"]
    _write_register(books, (*preamble, headers, [None] * len(headers), sale))
    _write_register(notes, (*preamble, [*headers, "Note Type"], [None] * (len(headers) + 1), credit))
    arguments[arguments.index("--workbook") + 1] = str(books)
    result = subprocess.check_output([*module, *arguments, "--tally-creditnotes", str(notes)], text=True)
    assert json.loads(result)["status"] == "completed"
    workbook = load_workbook(output, read_only=True)
    try:
        assert any("CN001" in row for row in workbook["full_reco"].values)
    finally:
        workbook.close()


def _verify_installed_templates(launcher, fixture):
    from openpyxl import load_workbook

    command = [launcher, "template"]
    listing = subprocess.check_output(command, cwd=fixture, text=True)
    defaults = {
        "purchase": ("Purchase_Register_Template.xlsx", "Purchase_Register"),
        "sales": ("Sales_Register_Template.xlsx", "Sales_Register"),
        "random": ("Random_Reco_Template.xlsx", "Random_Reco"),
    }
    assert json.loads(subprocess.check_output([*command, "--json"], cwd=fixture, text=True))["types"] == list(defaults)
    for kind, (filename, sheet_name) in defaults.items():
        assert kind in listing
        result = json.loads(subprocess.check_output([*command, kind, "--json"], cwd=fixture, text=True))
        path = fixture / filename
        assert result["status"] == "completed" and Path(result["output"]).samefile(path)
        workbook = load_workbook(path, read_only=True)
        try:
            assert workbook.sheetnames == [sheet_name]
        finally:
            workbook.close()

    custom = fixture / "custom.xlsx"
    subprocess.check_call([*command, "sales", "--out", str(custom)], cwd=fixture)
    original = custom.read_bytes()
    refused = subprocess.run([*command, "random", "--out", str(custom), "--json"],
                             cwd=fixture, capture_output=True, text=True)
    assert refused.returncode == 1, refused.stderr or refused.stdout
    error = json.loads(refused.stdout)
    assert error["code"] == "INPUT_ERROR" and "already exists" in error["message"]
    assert custom.read_bytes() == original

    csv_input, output, arguments = _inputs(fixture)
    with csv_input.open(newline="") as stream:
        row = next(csv.DictReader(stream))
    purchase = fixture / defaults["purchase"][0]
    workbook = load_workbook(purchase)
    try:
        sheet = workbook.active
        for header in sheet[1]:
            if header.value in row:
                sheet.cell(row=2, column=header.column, value=row[header.value])
        workbook.save(purchase)
    finally:
        workbook.close()
    arguments[arguments.index("--workbook") + 1] = str(purchase)
    result = json.loads(subprocess.check_output(_with_company_confirmation([launcher, *arguments], fixture), cwd=fixture, text=True))
    assert result["status"] == "completed" and result["summary"]["Exact"] == 1 and output.is_file()


def _verify_installed_match(commands, fixture):
    row = {"row_id": "1", "gstin": "27ABCDE1234F1Z5", "invoice_no_raw": "INV001", "invoice_no_norm": "",
           "invoice_date": "2025-04-01", "doc_type": "INV", "original_inv_ref": "", "taxable_value": 100,
           "igst": 0, "cgst": 9, "sgst": 9, "cess": 0, "supply_type": "intrastate", "declared_invoice_value": 118}
    prepared = fixture / "prepared.json"
    prepared.write_text(json.dumps({"datasets": [{"dataset_id": "books", "role": "anchor", "rows": [row]},
        {"dataset_id": "2b", "role": "satellite", "rows": [row | {"row_id": "2"}]}],
        "config": {"anchor_dataset_id": "books"}}), encoding="utf-8")
    for index, command in enumerate(commands):
        schema = json.loads(subprocess.check_output([*command, "reco", "match", "--schema", "--json"], text=True))
        assert schema["status"] == "completed" and "$defs" in schema["schema"], schema
        output = fixture / f"match-{index}.json"
        result = json.loads(subprocess.check_output(
            [*command, "reco", "match", "--input", str(prepared), "--out", str(output), "--json", "--quiet"], text=True))
        assert result["counts"]["by_tier"]["Exact"] == 1 and output.is_file(), result
        assert result["fulminate_version"] == version("fulminate")
        reused = subprocess.run([*command, "reco", "match", "--input", str(prepared), "--out", str(output), "--json"],
                                capture_output=True, text=True)
        assert reused.returncode == 1 and json.loads(reused.stdout)["code"] == "INPUT_ERROR"
    legacy = subprocess.check_output([sys.executable, "-I", "-m", "fulminate.cli.reco_match", "--schema", "--json"],
                                     text=True)
    assert json.loads(legacy)["status"] == "completed"


def _verify_installed_package():
    from openpyxl import load_workbook

    module = [sys.executable, "-I", "-m", "fulminate"]
    executable = "fulminate.exe" if sys.platform == "win32" else "fulminate"
    launcher = str(Path(sys.executable).with_name(executable))
    for command in (module, [launcher]):
        help_output = subprocess.check_output([*command, "--help"], text=True)
        assert "reco" in help_output and "skill" in help_output and "conso" not in help_output
        assert subprocess.check_output([*command, "--version"], text=True).strip() == f"fulminate {version('fulminate')}"

    markdown = subprocess.check_output([*module, "skill"], encoding="utf-8")
    result = subprocess.check_output([*module, "skill", "--json"], encoding="utf-8")
    assert json.loads(result) == {"status": "completed", "skill": markdown}
    assert markdown.startswith("---\nname: fulminate-reco\n") and "--answers" in markdown
    assert "portal tasks" not in markdown and "MCP" not in markdown

    unavailable = subprocess.run([*module, "conso", "--json"], capture_output=True, text=True)
    assert unavailable.returncode == 1 and not unavailable.stderr
    assert json.loads(unavailable.stdout)["code"] == "MODULE_UNAVAILABLE"
    for name in ("fulminate.Application.mcp_server", "fulminate.Application.sidecar", "fulminate.cli.commands"):
        assert find_spec(name) is None, name

    with TemporaryDirectory() as temporary:
        fixture = Path(temporary)
        _, output, arguments = _inputs(fixture)
        settings = fixture / "settings.json"
        settings.write_text('{"show_match_step": true}', encoding="utf-8")
        command = _with_company_confirmation([launcher, *arguments, "--settings", str(settings)], fixture)
        completed = json.loads(subprocess.check_output(command, cwd=fixture, text=True))
        assert completed["summary"]["Exact"] == 1
        assert completed["effective_settings"]["show_match_step"] is True
        workbook = load_workbook(output, read_only=True)
        try:
            assert "Match Step" in next(workbook["full_reco"].values)
        finally:
            workbook.close()

        excel, tally = fixture / "excel", fixture / "tally"
        excel.mkdir()
        tally.mkdir()
        _verify_installed_excel_review(module, excel)
        _verify_installed_tally(module, tally)
        templates = fixture / "templates"
        templates.mkdir()
        _verify_installed_templates(launcher, templates)
        matching = fixture / "matching"
        matching.mkdir()
        _verify_installed_match((module, [launcher]), matching)

    print("Verified standalone help, version, skill, package isolation, register templates, generic matching, "
          "and CSV, Excel, and Tally reconciliation.")


if __name__ == "__main__":
    _verify_installed_package()
