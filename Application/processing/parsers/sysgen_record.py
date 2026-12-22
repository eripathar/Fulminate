"""Storage-independent SysGen GSTR-3B extraction facts."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
from os import fstat
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


TAX_HEADS = ("IGST", "CGST", "SGST", "Cess")
ROW_KEYS = ("4a1", *(f"4a{section}_{row}" for section in (3, 4, 5) for row in "abcd"))
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024


def is_sysgen_filename(path: Path) -> bool:
    name = path.stem.lower().replace("_", "").replace("-", "").replace(" ", "")
    return path.suffix.lower() == ".pdf" and (
        "sysgen" in name or "systemgenerated" in name or path.stem.lower().startswith("sys_")
    )


class CellState(StrEnum):
    VALUE = "value"
    NOT_APPLICABLE = "not_applicable"
    MISSING = "missing"
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class SourceSnapshot:
    content: bytes
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sha256", sha256(self.content).hexdigest())

    @classmethod
    def from_bytes(cls, content: bytes) -> SourceSnapshot:
        return cls(content)

    @classmethod
    def read(cls, path: Path) -> SourceSnapshot:
        from Application.processing.source_files.file_access import report_source_lock

        with report_source_lock(path), path.open("rb") as stream:
            size = fstat(stream.fileno()).st_size
            if size > MAX_SNAPSHOT_BYTES:
                raise ValueError("The PDF exceeds the supported 64 MB preparation size.")
            content = stream.read(size + 1)
        if len(content) != size:
            raise ValueError("The PDF changed while being read.")
        return cls(content)


@dataclass(frozen=True)
class Cell:
    state: CellState
    amount: Decimal | None = None
    page: int | None = None

    def __post_init__(self) -> None:
        if (self.amount is not None) != (self.state is CellState.VALUE):
            raise ValueError("An amount is only allowed for a known cell.")
        if self.amount is not None and not self.amount.is_finite():
            raise ValueError("The amount must be finite.")
        if self.page is not None and (type(self.page) is not int or self.page < 1):
            raise ValueError("The page number must be positive.")


@dataclass(frozen=True)
class SysGenFacts:
    kind: str
    gstin: str
    period: str
    trade_name: str
    arn: str
    rows: Mapping[str, tuple[Cell, ...]]
    issues: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in {"sysgen", "filed_3b", "other", "unknown"}:
            raise ValueError("Invalid PDF document kind.")
        if set(self.rows) != set(ROW_KEYS) or any(len(row) != len(TAX_HEADS) for row in self.rows.values()):
            raise ValueError("The extraction has an incomplete cell layout.")
        object.__setattr__(self, "rows", MappingProxyType(dict(self.rows)))

    @property
    def outcome(self) -> str:
        if self.kind == "unknown" or not any(cell.state is CellState.VALUE for row in self.rows.values() for cell in row):
            return "failed"
        if self.issues or not self.gstin or not self.period or any(
            cell.state in (CellState.MISSING, CellState.UNREADABLE) for row in self.rows.values() for cell in row
        ):
            return "partial"
        return "complete"

    def amounts(self, row: str) -> dict[str, Decimal] | None:
        """Return a comparable row, leaving nonapplicable heads absent."""
        cells = self.rows[row]
        if self.kind != "sysgen" or any(cell.state in (CellState.MISSING, CellState.UNREADABLE) for cell in cells):
            return None
        return {tax: cell.amount for tax, cell in zip(TAX_HEADS, cells) if cell.amount is not None}

    def matches(self, gstin: str, period: str) -> bool:
        return (self.kind == "sysgen" and bool(self.gstin and self.period)
                and (not gstin or self.gstin == gstin.upper()) and (not period or self.period == period))

    @property
    def has_4a5_net(self) -> bool:
        return self.kind == "sysgen" and all(cell.state is CellState.VALUE for cell in self.rows["4a5_d"])
