from __future__ import annotations
from Application.processing.source_files.file_access import report_source_lock
from Application.processing.source_files.xlsx_workbook import INVALID_XLSX_MESSAGE, XLSX_INPUT_SUFFIXES, open_xlsx_stream
from Application.excel_metadata import save_export

import io
import secrets
import shutil
import threading
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from platformdirs import user_cache_dir
from sqlalchemy import select

from Application.credentials.database import Client, ClientLogin, ClientSegment, Segment
from Application.credentials.service import CredentialService

if TYPE_CHECKING:
    from openpyxl import Workbook

CLIENT_COLUMNS = (
    "client_id", "Name", "Mobile", "Email", "GST_username", "GST_password", "GSTIN",
    "IT_login", "IT_pwd", "PAN", "IT_TDS_login", "IT_TDS_pwd", "TAN", "segments",
)
MAX_WORKBOOK_BYTES = 15 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 200
MAX_WORKSHEET_ROWS = 5_001
MAX_WORKSHEET_CELLS = 100_000


def validate_workbook_bytes(data: bytes) -> None:
    if not data or len(data) > MAX_WORKBOOK_BYTES:
        raise ValueError("WORKBOOK_SIZE_LIMIT")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_ENTRIES or sum(item.file_size for item in entries) > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("WORKBOOK_EXPANSION_LIMIT")
            if "xl/workbook.xml" not in archive.namelist():
                raise ValueError(INVALID_XLSX_MESSAGE)
            if any(name.startswith("xl/externalLinks/") for name in archive.namelist()):
                raise ValueError("WORKBOOK_EXTERNAL_LINKS_NOT_ALLOWED")
            for item in entries:
                if item.file_size > MAX_UNCOMPRESSED_BYTES or (
                    item.compress_size and item.file_size / item.compress_size > 200
                ):
                    raise ValueError("WORKBOOK_EXPANSION_LIMIT")
                if item.filename.startswith("xl/worksheets/") and b"<f" in archive.read(item):
                    raise ValueError("WORKBOOK_FORMULAS_NOT_ALLOWED")
    except zipfile.BadZipFile as exc:
        raise ValueError(INVALID_XLSX_MESSAGE) from exc
    with open_xlsx_stream(io.BytesIO(data)) as workbook:
        cell_count = 0
        for sheet in workbook.worksheets:
            if sheet.max_row > MAX_WORKSHEET_ROWS or sheet.max_column > len(CLIENT_COLUMNS) + 10:
                raise ValueError("WORKBOOK_DIMENSION_LIMIT")
            for row_number, row in enumerate(sheet.iter_rows(), start=1):
                if row_number > MAX_WORKSHEET_ROWS:
                    raise ValueError("WORKBOOK_DIMENSION_LIMIT")
                cell_count += len(row)
                if cell_count > MAX_WORKSHEET_CELLS:
                    raise ValueError("WORKBOOK_CELL_LIMIT")


class ClientWorkbookStaging:
    def __init__(self) -> None:
        self._root = None
        self._paths: dict[str, tuple[Path, str]] = {}
        self._managed_templates: dict[str, Path] = {}
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        from Application.storage_paths import processing_temp
        return self._root if self._root is not None else processing_temp("client-imports")

    @root.setter
    def root(self, value: Path) -> None:
        self._root = Path(value)

    def stage_bytes(self, filename: str, data: bytes) -> dict[str, str]:
        if Path(filename).suffix.lower() not in XLSX_INPUT_SUFFIXES:
            raise ValueError("ONLY_XLSX_SUPPORTED")
        validate_workbook_bytes(data)
        staging_id = secrets.token_hex(16)
        target = self.root / f"{staging_id}.xlsx"
        from Application.storage_paths import private_directory
        private_directory(self.root)
        target.write_bytes(data)
        with self._lock:
            self._paths[staging_id] = (target, Path(filename).name)
        return {"staging_id": staging_id, "filename": Path(filename).name}

    def stage_path(self, source: Path) -> dict[str, str]:
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise ValueError("WORKBOOK_NOT_FOUND")
        if path.stat().st_size > MAX_WORKBOOK_BYTES:
            raise ValueError("WORKBOOK_SIZE_LIMIT")
        with report_source_lock(path), path.open("rb") as stream:
            data = stream.read(MAX_WORKBOOK_BYTES + 1)
        return self.stage_bytes(path.name, data)

    def resolve(self, staging_id: str) -> Path:
        with self._lock:
            record = self._paths.get(str(staging_id))
        if record is None or not record[0].is_file():
            raise ValueError("WORKBOOK_STAGE_EXPIRED")
        return record[0]

    def filename(self, staging_id: str) -> str:
        with self._lock:
            record = self._paths.get(str(staging_id))
        if record is None:
            raise ValueError("WORKBOOK_STAGE_EXPIRED")
        return record[1]

    def remove(self, staging_id: str) -> None:
        with self._lock:
            record = self._paths.pop(str(staging_id), None)
        if record is not None:
            record[0].unlink(missing_ok=True)

    def register_managed_template(self, path: Path) -> str:
        cleanup_id = secrets.token_urlsafe(24)
        with self._lock:
            self._managed_templates[cleanup_id] = Path(path).resolve()
        return cleanup_id

    def delete_managed_template(self, cleanup_id: str) -> bool:
        with self._lock:
            path = self._managed_templates.pop(str(cleanup_id), None)
        if path is None:
            raise ValueError("CLIENT_TEMPLATE_CLEANUP_EXPIRED")
        if not path.is_file():
            return False
        path.unlink()
        return True

    def cleanup(self) -> None:
        for path in self.root.glob("*.xlsx"):
            path.unlink(missing_ok=True)
        with self._lock:
            self._paths.clear()
            self._managed_templates.clear()


def _literal(cell, value: object) -> None:
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def _base_workbook() -> tuple[Workbook, object]:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Clients"
    sheet.append(CLIENT_COLUMNS)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:N1"
    return workbook, sheet


def template_workbook_bytes() -> bytes:
    workbook, _sheet = _base_workbook()
    instructions = workbook.create_sheet("Instructions")
    instructions.append(["Fulminate client import template"])
    instructions.append(["Keep client_id for updates. Leave it blank only for a new client."])
    instructions.append(["Complete every field in a portal section. segments is comma-separated; blank means unmapped."])
    instructions.append(["Passwords in this workbook are plaintext. Store and share it carefully."])
    output = io.BytesIO()
    save_export(workbook, output, 'client_template')
    workbook.close()
    return output.getvalue()


def export_workbook_bytes(service: CredentialService, *, include_passwords: bool) -> tuple[bytes, int]:
    workbook, sheet = _base_workbook()
    client_names: list[str] = []
    with service.database.session_factory() as session:
        clients = list(session.scalars(select(Client).order_by(Client.name, Client.client_id)).all())
        for client in clients:
            logins = {
                item.portal_type: item
                for item in session.scalars(select(ClientLogin).where(ClientLogin.client_id == client.client_id)).all()
            }
            segments = list(session.scalars(
                select(Segment.display_name)
                .join(ClientSegment, ClientSegment.segment_id == Segment.segment_id)
                .where(ClientSegment.client_id == client.client_id)
                .order_by(Segment.display_name)
            ).all())
            gst, income_tax, tds = logins.get("GST"), logins.get("IT"), logins.get("TDS")
            values = (
                client.client_id, client.name, client.mobile, client.email,
                gst.username if gst else "", service.cipher.decrypt_password(gst) if gst and include_passwords else "",
                gst.identifier_value if gst else "", income_tax.username if income_tax else "",
                service.cipher.decrypt_password(income_tax) if income_tax and include_passwords else "",
                income_tax.identifier_value if income_tax else "", tds.username if tds else "",
                service.cipher.decrypt_password(tds) if tds and include_passwords else "",
                tds.identifier_value if tds else "", ", ".join(segments),
            )
            sheet.append([""] * len(CLIENT_COLUMNS))
            for column, value in enumerate(values, start=1):
                _literal(sheet.cell(sheet.max_row, column), value)
            client_names.append(client.name)
    output = io.BytesIO()
    save_export(workbook, output, 'clients', names=client_names)
    workbook.close()
    return output.getvalue(), len(client_names)


def save_workbook_bytes(data: bytes, destination: Path) -> Path:
    target = Path(destination).expanduser().resolve()
    if target.suffix.lower() != ".xlsx":
        raise ValueError("ONLY_XLSX_SUPPORTED")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(6)}.tmp")
    try:
        temporary.write_bytes(data)
        shutil.move(str(temporary), str(target))
    finally:
        temporary.unlink(missing_ok=True)
    return target


client_workbook_staging = ClientWorkbookStaging()
