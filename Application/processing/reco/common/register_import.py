"""Shared register-import specifications, preparation, and template rendering."""

from __future__ import annotations
from Application.excel_metadata import excel_writer

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Mapping

import pandas as pd
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

from Application.constants import (
    PURCHASE_REGISTER_COLUMNS_REQUIRED,
    PURCHASE_REGISTER_SHEET_NAME,
    SALES_REGISTER_COLUMNS,
    SALES_REGISTER_COLUMNS_REQUIRED,
    SALES_REGISTER_SHEET_NAME,
)
from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    PROLOGUE_SOURCE_ROW_COLUMN,
    PrologueSchema,
    load_source_dataframe,
    prepare_prologue_dataframe,
    stamp_invoice_value_provenance,
)
from Application.processing.algo.v2.prologue_tax_basis import (
    annotate_tax_basis,
    apply_tax_basis_selections,
)
from Application.processing.algo.v2.prologue_models import SUPPLIER_GSTIN_INTERNAL_COLUMNS, TOTAL_TAX_IN_SOURCE_ATTR, TOTAL_TAX_SUPPLIED_COLUMN
from Application.processing.reco.common.minimal_register import prepare_sparse_register

TOTAL_TAX_INSTRUCTION = "← Use Total Tax only if you don’t have individual tax heads"
REGISTER_NUMERIC_COLUMNS = (
    "Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value", "Total Tax",
)
_REGISTER_AMOUNT = re.compile(
    r"-?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]*)?|\.[0-9]+)"
)
_GSTIN_TEXT = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]{3}", re.IGNORECASE)
_COMMON_ALIASES = {
    "Invoice No.": "Invoice number",
    "Invoice No": "Invoice number",
    "Inv No": "Invoice number",
    "Taxable Value": "Taxable value",
    "Taxable": "Taxable value",
    "Reference": "Books S.No.",
    "S.No.": "Books S.No.",
    "Total Tax (optional)": "Total Tax",
    "Total GST": "Total Tax",
}


@dataclass(frozen=True)
class RegisterImportSpec:
    key: str
    label: str
    sheet_name: str
    required_columns: tuple[str, ...]
    template_columns: tuple[str, ...]
    gstin_column: str
    name_column: str
    aliases: Mapping[str, str] = field(default_factory=dict)
    text_columns: tuple[str, ...] = ()
    dropdowns: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    default_blank_document_type: str | None = None

    @property
    def schema(self) -> PrologueSchema:
        return PrologueSchema(
            label=self.label,
            required_columns=self.required_columns,
            column_aliases={**_COMMON_ALIASES, **self.aliases},
            numeric_columns=REGISTER_NUMERIC_COLUMNS,
            text_columns=(self.name_column, "Books S.No.", *self.text_columns),
            gstin_column=self.gstin_column,
            defaults={
                self.name_column: "",
                "Invoice Value": 0.0,
                "Total Tax": 0.0,
                "Books S.No.": "",
                PROLOGUE_NOTE_COLUMN: "",
            },
            zero_tax_heads_are_absent=True,
        )


PURCHASE_REGISTER_IMPORT = RegisterImportSpec(
    key="purchase",
    label="Purchase Register",
    sheet_name=PURCHASE_REGISTER_SHEET_NAME,
    required_columns=tuple(PURCHASE_REGISTER_COLUMNS_REQUIRED),
    template_columns=(
        "Books S.No.", "Supplier GSTIN", "Supplier name", "Invoice number", "Invoice Date",
        "Invoice Value", "Taxable value", "IGST", "CGST", "SGST", "Cess", "Document type", "Total Tax",
    ),
    gstin_column="Supplier GSTIN",
    name_column="Supplier name",
    aliases={"GSTIN": "Supplier GSTIN", "Supplier Name": "Supplier name"},
    dropdowns={"Document type": ("B2B", "CREDIT NOTE", "DEBIT NOTE")},
    default_blank_document_type="OTHER",
)

_SALES_TEXT_COLUMNS = (
    "GSTR-1 Section", "HSN/SAC", "Goods/Services", "Place of supply",
    "Original invoice reference", "Movement type", "EWB expected",
    "Shipping bill number", "Shipping bill date", "Port code", "Supply Treatment",
    "Document Status", "EWB Number", "Item Description", "Remarks",
)
SALES_REGISTER_IMPORT = RegisterImportSpec(
    key="sales",
    label="Sales Register",
    sheet_name=SALES_REGISTER_SHEET_NAME,
    required_columns=tuple(SALES_REGISTER_COLUMNS_REQUIRED),
    template_columns=("Reference", *(column for column in SALES_REGISTER_COLUMNS if column != "Books S.No.")),
    gstin_column="Recipient GSTIN",
    name_column="Recipient name",
    aliases={
        "GSTIN": "Recipient GSTIN", "Recipient Name": "Recipient name",
        "Customer GSTIN": "Recipient GSTIN", "Customer Name": "Recipient name",
    },
    text_columns=_SALES_TEXT_COLUMNS,
    dropdowns={
        "Document type": ("B2B", "B2CL", "EXP", "CREDIT NOTE", "DEBIT NOTE", "BILL OF SUPPLY", "DELIVERY CHALLAN", "OTHER"),
        "GSTR-1 Section": ("B2B", "B2CL", "B2CS", "EXP", "CDNR", "CDNUR", "NIL", "AT", "ATADJ", "OTHER"),
        "Goods/Services": ("Goods", "Services", "Mixed", "Unknown"),
        "Movement type": ("Supply", "Export", "Job Work", "Job Work Return", "Branch Transfer", "Sales Return", "Own Use", "Exhibition/Fair", "No Goods Movement", "Other"),
        "EWB expected": ("Yes", "No", "Review", "Unknown"),
        "Supply Treatment": ("Regular", "Export with payment", "Export without payment", "SEZ with payment", "SEZ without payment", "Deemed export", "Nil/Exempt/Non-GST", "Other"),
        "Document Status": ("Active", "Cancelled", "Amended", "Unknown"),
    },
)

RANDOM_REGISTER_IMPORT = RegisterImportSpec(
    key="random",
    label="Random Reco Register",
    sheet_name="Random_Reco",
    required_columns=tuple(PURCHASE_REGISTER_COLUMNS_REQUIRED),
    template_columns=(
        "Reference", "Party GSTIN", "Party Name", "Invoice number", "Invoice Date",
        "Invoice Value", "Taxable value", "IGST", "CGST", "SGST", "Cess", "Document type", "Total Tax",
    ),
    gstin_column="Supplier GSTIN",
    name_column="Supplier name",
    aliases={
        "GSTIN": "Supplier GSTIN",
        "Party GSTIN": "Supplier GSTIN",
        "Name": "Supplier name",
        "Supplier Name": "Supplier name",
        "Party Name": "Supplier name",
    },
    dropdowns={"Document type": ("B2B", "CREDIT NOTE", "DEBIT NOTE", "OTHER")},
    default_blank_document_type="OTHER",
)


def load_register_dataframe(path: Path, spec: RegisterImportSpec) -> pd.DataFrame:
    raw = load_source_dataframe(Path(path), sheet_name=spec.sheet_name)
    return prepare_register_dataframe(raw, spec, from_file=True)


def prepare_register_dataframe(
    df: pd.DataFrame, spec: RegisterImportSpec, *, from_file: bool = False,
) -> pd.DataFrame:
    working = df.drop(columns=[TOTAL_TAX_INSTRUCTION], errors="ignore")
    schema = spec.schema
    working = normalize_register_amounts(working, schema.column_aliases, from_file=from_file)
    if spec.default_blank_document_type:
        working = _default_blank_document_type(working, spec.default_blank_document_type)
    if spec.key == "purchase":
        working = working.drop(columns=[column for column in working if str(column).strip() in SUPPLIER_GSTIN_INTERNAL_COLUMNS])
        stamp_invoice_value_provenance(working)
        total_column = next(
            (column for column in working if schema.column_aliases.get(str(column).strip(), str(column).strip()) == "Total Tax"),
            None,
        )
        working.attrs[TOTAL_TAX_IN_SOURCE_ATTR] = total_column is not None
        working[TOTAL_TAX_SUPPLIED_COLUMN] = working[total_column].notna() if total_column is not None else False
    try:
        return prepare_prologue_dataframe(working, schema=schema)
    except ValueError as exc:
        if "Missing required columns" not in str(exc):
            raise
        return refresh_import_tax_basis(prepare_sparse_register(
            working,
            label=spec.label,
            required_columns=spec.required_columns,
            aliases=schema.column_aliases,
            gstin_column=spec.gstin_column,
            name_column=spec.name_column,
        ))


def normalize_register_amounts(
    df: pd.DataFrame, aliases: Mapping[str, str], *, from_file: bool = False,
    source_columns: Mapping[str, str] | None = None,
    amount_source: tuple[str, str] | None = None,
) -> pd.DataFrame:
    working = df.copy()
    rows = working.get(PROLOGUE_SOURCE_ROW_COLUMN, range(2, len(working) + 2))
    for index, column in enumerate(working.columns):
        name = str(column).strip()
        if aliases.get(name, name) not in REGISTER_NUMERIC_COLUMNS:
            continue
        source_name = source_columns.get(name, name) if source_columns else name
        amounts = []
        for row, value in zip(rows, working.iloc[:, index]):
            text = str(value).strip()
            # File readers retain blank cells as empty text and use NaN for Excel errors.
            if not text or value is None or value is pd.NA or (not from_file and pd.isna(value)):
                amounts.append(None)
                continue
            try:
                if isinstance(value, str):
                    accounting_negative = text.startswith("(") and text.endswith(")")
                    if accounting_negative:
                        text = text[1:-1].strip()
                    text = text.removeprefix("\u20b9").strip()
                    if not _REGISTER_AMOUNT.fullmatch(text) or (accounting_negative and text.startswith("-")):
                        raise InvalidOperation
                    if accounting_negative:
                        text = "-" + text
                amount = Decimal(text.replace(",", ""))
                if not amount.is_finite():
                    raise InvalidOperation
                amount.quantize(Decimal("0.01"))
            except InvalidOperation:
                if amount_source is not None:
                    raise RegisterAmountError(amount_source, int(row), source_name, str(value)) from None
                raise ValueError(f"Invalid amount at row {row}, column {source_name}.") from None
            amounts.append(amount)
        working.isetitem(index, amounts)
    return working


class RegisterAmountError(ValueError):
    def __init__(self, source: tuple[str, str], row: int, column: str, value: str):
        def safe(text: str) -> str:
            return _GSTIN_TEXT.sub("[GSTIN]", " ".join(text.split()))[:80]

        filename, sheet = map(safe, source)
        column, value = safe(column), safe(value)
        self.details = {"source": filename, "sheet": sheet, "row": row, "column": column, "value": value}
        super().__init__(f"Invalid amount in {filename}, sheet {sheet}, row {row}, column {column}: {value!r}.")


def _default_blank_document_type(df: pd.DataFrame, default: str) -> pd.DataFrame:
    """Default absent or blank types without replacing supplied unknown values."""
    working = df.copy()
    working.columns = [str(column).strip() for column in working.columns]
    if "Document type" not in working.columns:
        working["Document type"] = default
        return working
    values = working["Document type"].fillna("").astype(str).str.strip()
    working["Document type"] = values.mask(values.eq(""), default)
    return working


def refresh_import_tax_basis(df: pd.DataFrame) -> pd.DataFrame:
    return annotate_tax_basis(df, zero_tax_heads_are_absent=True)


def apply_import_tax_basis_selections(df: pd.DataFrame, selections: dict[str, object]) -> pd.DataFrame:
    return apply_tax_basis_selections(df, selections, zero_tax_heads_are_absent=True)


def generate_register_template(path: Path, spec: RegisterImportSpec) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = (*spec.template_columns, TOTAL_TAX_INSTRUCTION)
    with excel_writer(path, 'register', engine="openpyxl") as writer:
        pd.DataFrame(columns=columns).to_excel(writer, sheet_name=spec.sheet_name, index=False)
        worksheet = writer.book[spec.sheet_name]
        header_to_col = {
            str(worksheet.cell(row=1, column=column).value or "").strip(): column
            for column in range(1, worksheet.max_column + 1)
        }
        for name in ("Reference", "Books S.No.", spec.gstin_column, "Party GSTIN", "Invoice number", "Invoice Date", "Document type"):
            column = header_to_col.get(name)
            if column:
                worksheet.column_dimensions[get_column_letter(column)].number_format = "@"
                for row in range(2, 500):
                    worksheet.cell(row=row, column=column).number_format = "@"
        for header, values in spec.dropdowns.items():
            _add_dropdown(worksheet, header_to_col, header, values)
    return path


def _add_dropdown(worksheet, header_to_col: dict[str, int], header: str, values: tuple[str, ...]) -> None:
    column = header_to_col.get(header)
    if not column:
        return
    validation = DataValidation(type="list", formula1=f'"{",".join(values)}"', allow_blank=True)
    validation.error = f"Select a valid {header} value."
    validation.errorTitle = "Invalid value"
    validation.prompt = f"Choose {header} from the list."
    validation.promptTitle = header
    validation.showErrorMessage = True
    validation.showInputMessage = True
    validation.add(f"{get_column_letter(column)}2:{get_column_letter(column)}1048576")
    worksheet.add_data_validation(validation)


__all__ = [
    "PURCHASE_REGISTER_IMPORT", "RANDOM_REGISTER_IMPORT", "REGISTER_NUMERIC_COLUMNS",
    "SALES_REGISTER_IMPORT", "TOTAL_TAX_INSTRUCTION", "RegisterImportSpec",
    "apply_import_tax_basis_selections", "generate_register_template", "load_register_dataframe",
    "prepare_register_dataframe", "refresh_import_tax_basis",
]
