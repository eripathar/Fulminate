"""Selection contract for a single-year annual package."""
from pydantic import BaseModel, ConfigDict, Field

from Application.downloads.availability_catalog import DOWNLOAD_MATRIX_COLUMNS, requires_direct_api
from Application.modules.registry import has_module

PACKAGE_FY = "2025-26"
ANNUAL_RECO_KEY = "reco:8a_vs_2b"
RAW_TWO_B_KEY = "raw:GSTR2B_json"


def annual_reco_periods() -> list[str]:
    from Application.processing.reco.annual_8a_2b.adapter import fy_periods_with_8a_window

    return fy_periods_with_8a_window(PACKAGE_FY)


class AnnualPackageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    outputs: list[str] = Field(min_length=1, max_length=25)
    conso_validation: dict[str, bool] = Field(default_factory=dict)


class AnnualPackageStart(AnnualPackageSelection):
    request_id: str = Field(min_length=16, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class AnnualPackageAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt_id: str
    action: str
    session_id: str = ""
    selected_parts: list[str] = Field(default_factory=list, max_length=10)


def catalog() -> list[dict]:
    outputs = []
    pw, api = has_module("download-pw"), has_module("download-api")
    for column in DOWNLOAD_MATRIX_COLUMNS:
        # Temporarily exclude TDS/TCS from this package; its download workflow remains available.
        if column.key == "GSTR2X_pdf":
            continue
        if not column.actionable:
            continue
        available = has_module("ledgers") if column.group_label == "Ledgers" else pw
        if requires_direct_api(column.api_return_type):
            available = available and api
        if available:
            outputs.append({"key": "raw:" + column.key, "group": "Raw Returns",
                            "family": column.group_label, "label": column.label})
    outputs.extend({"key": "conso:" + kind, "group": "Conso", "family": "Conso", "label": label}
                   for kind, label in (("GSTR1", "GSTR-1"), ("GSTR2B", "GSTR-2B"), ("GSTR3B", "GSTR-3B")))
    if pw:
        from Application.returns.gstr9_browser import GSTR9_DOWNLOADS
        outputs.extend({"key": "portal:" + item.key, "group": "Portal Generated",
                        "family": "GSTR-9 Package", "label": item.label} for item in GSTR9_DOWNLOADS)
        outputs.append({"key": "comparison:tax_itc", "group": "Portal Generated",
                        "family": "Tax liabilities and ITC comparison", "label": "Tax liabilities and ITC comparison"})
        outputs.append({"key": "workings:gstr9", "group": "Workings", "family": "GSTR-9", "label": "GSTR-9 Draft Excel Workings"})
    if has_module("notices-basic"):
        outputs.append({"key": "notices:status", "group": "Notices", "family": "Notices", "label": "Status Excel — All Years"})
    outputs.append({"key": ANNUAL_RECO_KEY, "group": "Reco", "family": "Reco", "label": "8A vs 2B",
                    "periods": annual_reco_periods()})
    return outputs


def validate_selection(selection: AnnualPackageSelection) -> list[dict]:
    available = catalog()
    keys = {item["key"] for item in available}
    if set(selection.outputs) - keys or len(set(selection.outputs)) != len(selection.outputs):
        raise ValueError("Some selected outputs are unavailable. Reload the package selections.")
    if "workings:gstr9" in selection.outputs and not {"portal:summary_pdf", "portal:draft_pdf"}.issubset(selection.outputs):
        raise ValueError("Select both GSTR-9 PDFs for the draft working paper.")
    consos = {key.split(":")[1] for key in selection.outputs if key.startswith("conso:")}
    if set(selection.conso_validation) != consos:
        raise ValueError("Choose validation for each selected Conso.")
    return [item for item in available if item["key"] in selection.outputs]
