"""GSTR-2B JSON files for the standalone GSTR-9 workbook: native-path checks, private staging and month coverage."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from starlette.datastructures import UploadFile

from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
from Application.storage_paths import check_no_links

TWO_B_SUFFIX = ".json"
FY = "2025-26"
_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Windows device names, whatever the extension: CON.json opens the console on older Windows.
_RESERVED_NAME = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(\.|$)", re.I)
_LIMIT = "The selected Table 8A and GSTR-2B files exceed the 500 MB limit."
LOGGER = logging.getLogger(__name__)


class Table2BInputError(ValueError):
    """A plain-language reason the selected GSTR-2B files cannot be used."""


@dataclass
class TwoBSource:
    label: str
    upload: UploadFile | None = None
    path: str = ""


@dataclass
class TwoBInput:
    sources: list[TwoBSource] = field(default_factory=list)
    approved_gaps: tuple[str, ...] = ()  # the months the user agreed to continue without


@dataclass
class TwoBSelection:
    rows: list[dict]
    periods: list[str]
    absent: list[str]  # no file for the month
    incomplete: list[str]  # files given, but the month's set is not complete
    ignored: int  # files for months outside the window
    missing_plan: object = None  # the 2B resolver's plan, which the full 8A vs 2B reco reads
    confirmed_nil: bool = False

    @property
    def gaps(self) -> tuple[str, ...]:
        return tuple(sorted({*self.absent, *self.incomplete}))


def check_2b_paths(paths: list[str], *, used: int = 0) -> None:
    """Count and size every native file before any byte is read; Table 8A shares the byte limit."""
    total = used
    for raw in paths:
        source = Path(raw)
        check_no_links(source)
        if not source.is_absolute() or source.suffix.lower() != TWO_B_SUFFIX or not source.is_file():
            raise Table2BInputError("Select GSTR-2B JSON (.json) files.")
        total += source.stat().st_size
    if total > MAX_SOURCE_BYTES:
        raise Table2BInputError(_LIMIT)


def stage_2b(sources: list[TwoBSource], folder: Path) -> list[Path]:
    """Copy each file into its own private folder under its original name, which split-set checks read."""
    root = folder / "gstr2b"
    root.mkdir()
    staged, remaining = [], MAX_SOURCE_BYTES
    for index, source in enumerate(sources, 1):
        name = _UNSAFE_NAME.sub("_", Path((source.upload.filename or "") if source.upload else source.path).name)
        if _RESERVED_NAME.match(name):
            name = f"_{name}"
        if Path(name).suffix.lower() != TWO_B_SUFFIX or not Path(name).stem.strip(". "):
            raise Table2BInputError("Select GSTR-2B JSON (.json) files.")
        directory = root / str(index)
        directory.mkdir()
        target = directory / name
        if not source.upload:
            check_no_links(Path(source.path))
        before = remaining
        with (source.upload.file if source.upload else Path(source.path).open("rb")) as stream, target.open("xb") as out:
            if source.upload:
                stream.seek(0)
            while chunk := stream.read(1024 * 1024):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Table2BInputError(_LIMIT)
                out.write(chunk)
        if remaining == before:
            raise Table2BInputError(f"{source.label} is empty (0 bytes). Download it again from the portal, or remove it.")
        staged.append(target)
    return staged


def draft_gstin(draft_path: Path) -> str:
    from Application.processing.exporters.returns.gstr9_working_paper import parse_document
    return str(parse_document(draft_path, "draft", FY)["metadata"].get("gstin") or "").strip().upper()


def select_2b(paths: list[Path], gstin: str) -> TwoBSelection:
    """Read every file, require the PDFs' GSTIN in each one, and resolve the 19-month window."""
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file
    from Application.processing.reco.annual_8a_2b.adapter import fy_periods_with_8a_window
    from Application.processing.reco.purchase_2b.adapter import resolve_supplied_two_b
    periods = fy_periods_with_8a_window(FY)
    entries = []
    for path in paths:
        try:
            entry = inspect_gstr2b_json_file(path)
        except Exception:
            raise Table2BInputError(f"{path.name} could not be read as a GSTR-2B JSON file.") from None
        if entry["classification"] == "invalid" or not entry["period"]:
            raise Table2BInputError(f"{path.name} is not a GSTR-2B JSON file downloaded from the portal.")
        if not entry["gstin"]:
            raise Table2BInputError(f"{path.name} does not state its GSTIN, so it cannot be checked against the GSTR-9 PDFs.")
        if entry["gstin"] != gstin:
            raise Table2BInputError(f"{path.name} belongs to a different GSTIN than the GSTR-9 PDFs.")
        entries.append(entry)
    in_window = [entry for entry in entries if entry["period"] in periods]
    if not in_window:
        raise Table2BInputError("None of the GSTR-2B files is for Apr 2025 to Oct 2026.")
    try:
        resolution = resolve_supplied_two_b(in_window, periods, allow_missing_periods=True)
    except ValueError as exc:
        raise Table2BInputError(str(exc)) from None
    missing = list(resolution.missing_period_plan.missing_periods) if resolution.missing_period_plan else []
    supplied = {entry["period"] for entry in in_window}
    return TwoBSelection(
        rows=list(resolution.rows), periods=periods,
        absent=[period for period in missing if period not in supplied],
        incomplete=[period for period in missing if period in supplied],
        ignored=len(entries) - len(in_window),
        missing_plan=resolution.missing_period_plan, confirmed_nil=bool(getattr(resolution, "confirmed_nil", False)),
    )


def build_reco(eight_a_workbook, selection: TwoBSelection):
    """Run the annual 8A vs 2B reco in memory with the default 8A settings; None when it cannot be built."""
    try:
        from Application.processing.reco.annual_8a_2b.service import build_annual_reco
        from Application.processing.reco.common.two_way_reco_settings_store import (
            build_two_way_reco_effective_settings, canonical_to_purchase_algo_config,
        )
        effective = build_two_way_reco_effective_settings({}, "gstr8a_vs_2b")
        algo_config = {
            **canonical_to_purchase_algo_config(effective),
            # The working paper takes the Summary, full_reco and 2B sheets only.
            "partywise_reco_mode": "do_not_create", "unmatched_sheets_mode": "none",
            "eight_a_reco_include_source_only_sheets": False, "purchase_sysgen_validation_source": "none",
        }
        matching = dict(
            match_tolerance=effective["pass1_tax_probable_tol"], taxable_tolerance=effective["pass1_taxable_probable_tol"],
            date_tolerance_days=effective["pass1_date_probable_tol_days"],
            fuzzy_threshold=effective["pass1_doc_number_probable_percent"] / 100,
            strip_leading_zeros=effective["cleanup_doc_ignore_leading_zeros"], party_name_source="auto",
        )
        return build_annual_reco(
            eight_a_workbook, list(selection.rows), list(selection.periods), missing_period_plan=selection.missing_plan,
            confirmed_nil=selection.confirmed_nil, algo_config=algo_config, matching=matching,
            source_description="GSTR-9 working paper",
        )
    except Exception as exc:
        # Type only: messages can carry source values. The simple comparison is used instead.
        LOGGER.warning("GSTR-9 working paper: the 8A vs 2B reco could not be built: %s", type(exc).__name__)
        return None


def paper_identity(draft_path: Path):
    """The client header for the 8A vs 2B sheet, from the draft PDF; None when it cannot be read."""
    try:
        from Application.processing.clients.identity import ClientIdentity
        from Application.processing.exporters.returns.gstr9_working_paper import parse_document
        metadata = parse_document(draft_path, "draft", FY)["metadata"]
        gstin = str(metadata.get("gstin") or "").strip().upper()
        legal = str(metadata.get("legal_name") or "").strip()
        trade = str(metadata.get("trade_name") or "").strip()
        return ClientIdentity(gstin=gstin, legal_name=legal, trade_name=trade, display_name=trade or legal or gstin)
    except Exception as exc:
        LOGGER.warning("GSTR-9 working paper: the client header could not be read: %s", type(exc).__name__)
        return None


def add_2b(paper: Path, selection: TwoBSelection, eight_a_rows: list[dict] | None, reco=None, identity=None) -> dict:
    """Add the 2B sheets: the full 8A vs 2B reco when it was built, else (or if it fails) the simple comparison."""
    from Application.processing.exporters.returns.gstr9_table2b import Table2BWorkbookError, add_table2b, add_table2b_reco
    kind = None
    if eight_a_rows is not None:
        kind = "simple"
        if reco is not None:
            try:
                outcome = add_table2b_reco(paper, reco, periods=selection.periods, missing=selection.gaps, identity=identity)
                return {**outcome.as_response(), "ignored": selection.ignored, "reco": "full"}
            except Exception as exc:
                LOGGER.warning("GSTR-9 working paper: the 8A vs 2B reco sheets could not be added: %s", type(exc).__name__)
    try:
        outcome = add_table2b(paper, selection.rows, periods=selection.periods, missing=selection.gaps,
                              eight_a_rows=eight_a_rows)
    except Table2BWorkbookError:
        raise Table2BInputError("The GSTR-2B sheets could not be added. Try again without GSTR-2B.") from None
    return {**outcome.as_response(), "ignored": selection.ignored, **({"reco": kind} if kind else {})}
