from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select, update

from Application.credentials.crypto import ACTIVE_KEY_VERSION
from Application.credentials.database import Client, ClientLogin, ClientSegment, ImportBatch, ImportBatchRow, Segment, utc_now
from Application.credentials.service import PORTAL_IDENTIFIERS, CredentialService, _validate_identifier, normalize_segment_key
from Application.processing.clients.xlsx_repository import (
    CLIENT_ID_COLUMN,
    GST_PASSWORD_COLUMN,
    GST_USERNAME_COLUMN,
    LEGACY_PASSWORD_COLUMN,
    LEGACY_USERNAME_COLUMN,
)

PORTAL_COLUMNS = {
    "GST": (GST_USERNAME_COLUMN, GST_PASSWORD_COLUMN, "GSTIN"),
    "IT": ("IT_login", "IT_pwd", "PAN"),
    "TDS": ("IT_TDS_login", "IT_TDS_pwd", "TAN"),
}


@dataclass(frozen=True)
class ImportLogin:
    portal_type: str
    username: str
    password: str
    identifier: str


@dataclass(frozen=True)
class ImportRow:
    row_number: int
    client_id: str
    name: str
    mobile: str
    email: str
    segments: tuple[str, ...] | None
    logins: tuple[ImportLogin, ...]
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def workbook_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _dual_value(record: dict[str, object], canonical: str, legacy: str, row_number: int) -> str:
    current = _text(record.get(canonical))
    old = _text(record.get(legacy))
    if current and old and current != old:
        raise ValueError(f"ROW_{row_number}:CONFLICTING_{canonical.upper()}")
    return current or old


class ClientWorkbookImporter:
    def __init__(self, credentials: CredentialService) -> None:
        self.credentials = credentials

    @staticmethod
    def _read_rows(path: Path) -> list[ImportRow]:
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = next(
                (
                    candidate
                    for candidate in workbook.worksheets
                    if "Name" in {str(cell.value or "").strip() for cell in candidate[1]}
                    and {str(cell.value or "").strip() for cell in candidate[1]}
                    & {GST_USERNAME_COLUMN, LEGACY_USERNAME_COLUMN, "IT_login", "IT_TDS_login"}
                ),
                None,
            )
            if sheet is None:
                raise ValueError("This is not a Clients Template workbook. Download Template and use the Clients sheet.")
            headers = [str(cell.value or "").strip() for cell in sheet[1]]
            is_legacy_gst_layout = GST_USERNAME_COLUMN not in headers
            rows: list[ImportRow] = []
            for row_number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
                record = dict(zip(headers, values))
                row_errors: list[str] = []
                try:
                    gst_username = _dual_value(record, GST_USERNAME_COLUMN, LEGACY_USERNAME_COLUMN, row_number)
                    gst_password = _dual_value(record, GST_PASSWORD_COLUMN, LEGACY_PASSWORD_COLUMN, row_number)
                except ValueError as exc:
                    row_errors.append(str(exc).partition(":")[2] or str(exc))
                    gst_username = _text(record.get(GST_USERNAME_COLUMN)) or _text(record.get(LEGACY_USERNAME_COLUMN))
                    gst_password = _text(record.get(GST_PASSWORD_COLUMN)) or _text(record.get(LEGACY_PASSWORD_COLUMN))
                gstin = _text(record.get("GSTIN")).upper()
                it_username = _text(record.get("IT_login"))
                it_password = _text(record.get("IT_pwd"))
                portal_values = {
                    "GST": (gst_username, gst_password, gstin),
                    "IT": (
                        it_username,
                        it_password,
                        (_text(record.get("PAN")) or (gstin[2:12] if (it_username or it_password) and len(gstin) == 15 else "") or it_username).upper(),
                    ),
                    "TDS": (
                        _text(record.get("IT_TDS_login")),
                        _text(record.get("IT_TDS_pwd")),
                        (_text(record.get("TAN")) or _text(record.get("IT_TDS_login"))).upper(),
                    ),
                }
                has_non_gst_portal_attempt = any(any(parts) for portal, parts in portal_values.items() if portal != "GST")
                if not any(any(parts) for parts in portal_values.values()) and not _text(record.get(CLIENT_ID_COLUMN)):
                    continue
                logins: list[ImportLogin] = []
                partial_portals: list[str] = []
                for portal, parts in portal_values.items():
                    supplied = [bool(value) for value in parts]
                    if any(supplied) and not all(supplied):
                        partial_portals.append(portal)
                        continue
                    if all(supplied):
                        try:
                            _validate_identifier(portal, parts[2])
                            logins.append(ImportLogin(portal, parts[0], parts[1], parts[2]))
                        except ValueError:
                            row_errors.append(f"INVALID_{portal}_IDENTIFIER")
                name = _text(record.get("Name"))
                if not name:
                    row_errors.append("NAME_REQUIRED")
                # Legacy clients.xlsx files retain Username on IT/TDS-only rows.
                # Keep the incomplete GST section visible, but do not block their
                # complete IT/TDS credential from importing.
                reportable_partial_portals = [
                    portal for portal in partial_portals
                    if not (portal == "GST" and is_legacy_gst_layout and has_non_gst_portal_attempt)
                ]
                row_warnings = [f"PARTIAL_{portal}_LOGIN" for portal in reportable_partial_portals] if logins else []
                if not logins:
                    row_errors.extend(f"PARTIAL_{portal}_LOGIN" for portal in reportable_partial_portals)
                segments = None
                if "segments" in headers:
                    raw_segments = _text(record.get("segments"))
                    segments = tuple(dict.fromkeys(item for item in (part.strip() for part in raw_segments.split(",")) if item))
                rows.append(
                    ImportRow(
                        row_number=row_number,
                        client_id=_text(record.get(CLIENT_ID_COLUMN)),
                        name=name,
                        mobile=_text(record.get("Mobile")),
                        email=_text(record.get("Email")),
                        segments=segments,
                        logins=tuple(logins),
                        errors=tuple(dict.fromkeys(row_errors)),
                        warnings=tuple(dict.fromkeys(row_warnings)),
                    )
                )
            if not rows:
                raise ValueError("No client records were found in this workbook.")
            return rows
        finally:
            workbook.close()

    @staticmethod
    def _row_fingerprint(row: ImportRow, source_hash: str) -> dict:
        return {
            "client_id": row.client_id,
            "email": row.email,
            "logins": [
                {
                    "identifier": login.identifier,
                    "password_hash": hashlib.sha256(login.password.encode("utf-8")).hexdigest(),
                    "portal": login.portal_type,
                    "username": login.username,
                }
                for login in row.logins
            ],
            "mobile": row.mobile,
            "name": row.name,
            "row_number": row.row_number,
            "segments": list(row.segments) if row.segments is not None else None,
            "source_hash": source_hash,
        }

    @staticmethod
    def _resolve_identity(session, row: ImportRow) -> tuple[str | None, list[str]]:
        matches: dict[str, str] = {}
        if row.client_id:
            if not re.fullmatch(r"cl_[0-9a-f]{32}", row.client_id):
                return None, ["INVALID_CLIENT_ID"]
            if session.get(Client, row.client_id):
                matches["client_id"] = row.client_id
        gst = next((login for login in row.logins if login.portal_type == "GST"), None)
        for label, field, value in (
            ("gstin", ClientLogin.identifier_value, gst.identifier if gst else ""),
            ("gst_username", ClientLogin.username, gst.username if gst else ""),
        ):
            if value:
                owners = set(session.scalars(select(ClientLogin.client_id).where(field == value)).all())
                if len(owners) > 1:
                    return None, [f"AMBIGUOUS_{label.upper()}"]
                if owners:
                    matches[label] = owners.pop()
        owners = set(matches.values())
        if len(owners) > 1:
            return None, ["IDENTITY_CONFLICT"]
        if owners and len(matches) < sum(bool(value) for value in (row.client_id, gst.identifier if gst else "", gst.username if gst else "")):
            return None, ["IDENTITY_PARTIAL_MATCH"]
        return (next(iter(owners)) if owners else None), []

    def _receipt_fingerprint(self, row: ImportRow, filename: str) -> str:
        payload = self._row_fingerprint(row, "")
        payload.update({"purpose": "import-receipt", "fingerprint_version": 1, "filename": filename.casefold()})
        return self.credentials.cipher.confirmation_token(payload)

    def dry_run(self, source_path: Path, *, display_filename: str | None = None) -> dict:
        path = Path(source_path).expanduser().resolve()
        filename = Path(display_filename or path.name).name
        source_hash = workbook_sha256(path)
        rows = self._read_rows(path)
        previews: list[dict] = []
        errors: list[str] = []
        seen_ids: set[str] = set()
        seen_portals: set[tuple[str, str]] = set()
        with self.credentials.database.session_factory() as session:
            for row in rows:
                row_errors: list[str] = list(row.errors)
                receipt_fingerprint = self._receipt_fingerprint(row, filename)
                prior_exact = session.scalar(select(ImportBatchRow).where(ImportBatchRow.row_fingerprint == receipt_fingerprint))
                prior_position = session.scalar(
                    select(ImportBatchRow)
                    .join(ImportBatch, ImportBatch.batch_id == ImportBatchRow.batch_id)
                    .where(ImportBatch.filename == filename, ImportBatchRow.row_number == row.row_number)
                    .order_by(ImportBatchRow.receipt_id.desc())
                )
                if row.client_id and row.client_id in seen_ids:
                    row_errors.append("DUPLICATE_CLIENT_ID")
                seen_ids.add(row.client_id)
                resolved_id, identity_errors = self._resolve_identity(session, row)
                row_errors.extend(identity_errors)
                has_gst_identity = any(login.portal_type == "GST" for login in row.logins)
                if prior_position and not prior_exact and not row.client_id and not has_gst_identity:
                    row_errors.append("IT_TDS_IDENTITY_REVIEW_REQUIRED")
                target = resolved_id or row.client_id or f"new-row-{row.row_number}"
                for login in row.logins:
                    key = (target, login.portal_type)
                    if key in seen_portals:
                        row_errors.append(f"DUPLICATE_{login.portal_type}_ROW")
                    seen_portals.add(key)
                warnings: list[str] = list(row.warnings)
                for login in row.logins:
                    warnings.extend(
                        self.credentials._duplicate_warnings(
                            session,
                            username=login.username,
                            identifier_value=login.identifier,
                            client_id=resolved_id or row.client_id,
                        )
                    )
                warnings = sorted(set(warnings))
                fingerprint = self._row_fingerprint(row, source_hash)
                previews.append(
                    {
                        "row_number": row.row_number,
                        "action": "already_imported" if prior_exact else "update" if resolved_id else "create",
                        "client_id": prior_exact.client_id if prior_exact else resolved_id or row.client_id or None,
                        "portal_types": [login.portal_type for login in row.logins],
                        "segments": list(row.segments) if row.segments is not None else None,
                        "warnings": warnings,
                        "errors": row_errors,
                        "confirmation_token": self.credentials.cipher.confirmation_token(fingerprint) if warnings else None,
                        "receipt_fingerprint": receipt_fingerprint,
                    }
                )
                errors.extend(f"ROW_{row.row_number}:{code}" for code in row_errors)
        summary = {
            "create": sum(item["action"] == "create" and not item["errors"] for item in previews),
            "update": sum(item["action"] == "update" and not item["errors"] for item in previews),
            "already_imported": sum(item["action"] == "already_imported" for item in previews),
            "warnings": sum(bool(item["warnings"]) for item in previews),
            "valid": sum(not item["errors"] and item["action"] != "already_imported" for item in previews),
            "invalid": sum(bool(item["errors"]) for item in previews),
            "portal_counts": {
                portal: sum(
                    portal in item["portal_types"]
                    for item in previews
                    if not item["errors"] and item["action"] != "already_imported"
                )
                for portal in PORTAL_COLUMNS
            },
        }
        return {"source_hash": source_hash, "filename": filename, "rows": previews, "errors": errors, "summary": summary}

    def commit(self, source_path: Path, *, expected_hash: str, acknowledgements: dict[int, str], mode: str = "all", display_filename: str | None = None) -> dict:
        path = Path(source_path).expanduser().resolve()
        actual_hash = workbook_sha256(path)
        if not expected_hash or actual_hash != expected_hash:
            raise ValueError("WORKBOOK_HASH_MISMATCH")
        preview = self.dry_run(path, display_filename=display_filename)
        if mode not in {"all", "valid_rows"}:
            raise ValueError("INVALID_IMPORT_MODE")
        if preview["errors"] and mode == "all":
            raise ValueError("IMPORT_VALIDATION_FAILED")
        rows = self._read_rows(path)
        preview_by_row = {item["row_number"]: item for item in preview["rows"]}
        selected_rows = [row for row in rows if not preview_by_row[row.row_number]["errors"] and preview_by_row[row.row_number]["action"] != "already_imported"]
        for row in selected_rows:
            expected = preview_by_row[row.row_number]["confirmation_token"]
            if expected and acknowledgements.get(row.row_number, "") != expected:
                raise ValueError(f"ROW_{row.row_number}:DUPLICATE_ACKNOWLEDGEMENT_REQUIRED")

        created = 0
        updated = 0
        receipts: list[tuple[int, str, str, str]] = []
        batch_id = f"import_{uuid.uuid4().hex}"
        with self.credentials.database.session_factory.begin() as session:
            for row in selected_rows:
                client_id, identity_errors = self._resolve_identity(session, row)
                if identity_errors:
                    raise ValueError(f"ROW_{row.row_number}:{identity_errors[0]}")
                client = session.get(Client, client_id) if client_id else None
                if client is None:
                    client_id = row.client_id or f"cl_{uuid.uuid4().hex}"
                    client = Client(client_id=client_id, name=row.name, mobile=row.mobile, email=row.email)
                    session.add(client)
                    session.flush()
                    created += 1
                else:
                    client.name, client.mobile, client.email = row.name, row.mobile, row.email
                    client.record_version += 1
                    client.updated_at = utc_now()
                    updated += 1
                for source in row.logins:
                    login = session.scalar(
                        select(ClientLogin).where(
                            ClientLogin.client_id == client_id, ClientLogin.portal_type == source.portal_type
                        )
                    )
                    if login is None:
                        login = ClientLogin(
                            login_id=f"login_{uuid.uuid4().hex}",
                            client_id=client_id,
                            portal_type=source.portal_type,
                            username=source.username,
                            encrypted_password=b"pending",
                            identifier_type=PORTAL_IDENTIFIERS[source.portal_type],
                            identifier_value=source.identifier,
                            key_version=ACTIVE_KEY_VERSION,
                        )
                        session.add(login)
                    else:
                        login.username = source.username
                        login.identifier_value = source.identifier
                        login.record_version += 1
                    login.encrypted_password = self.credentials.cipher.encrypt_password(
                        client_id=client_id,
                        login_id=login.login_id,
                        portal_type=source.portal_type,
                        password=source.password,
                    )
                    login.password_updated_at = utc_now()
                    if self.credentials.cipher.decrypt_password(login) != source.password:
                        raise RuntimeError("CREDENTIAL_VERIFY_FAILED")
                if row.segments is not None:
                    session.execute(delete(ClientSegment).where(ClientSegment.client_id == client_id))
                    for display_name in row.segments:
                        key = normalize_segment_key(display_name)
                        segment = session.scalar(select(Segment).where(Segment.normalized_key == key))
                        if segment is None:
                            segment = Segment(segment_id=f"segment_{uuid.uuid4().hex}", display_name=display_name, normalized_key=key)
                            session.add(segment)
                            session.flush()
                        session.add(ClientSegment(client_id=client_id, segment_id=segment.segment_id))
                receipts.append((row.row_number, client_id, preview_by_row[row.row_number]["receipt_fingerprint"], "created" if client.record_version == 1 else "updated"))
            session.add(
                ImportBatch(
                    batch_id=batch_id,
                    source_hash=actual_hash,
                    filename=preview["filename"],
                    final_status="partial" if preview["errors"] else "completed",
                    created_count=created,
                    updated_count=updated,
                    warning_count=sum(len(item["warnings"]) for item in preview["rows"]),
                    error_count=len(preview["errors"]), safe_error_codes=json.dumps(preview["errors"]), completed_at=utc_now(),
                )
            )
            session.flush()
            for row_number, client_id, fingerprint, outcome in receipts:
                session.add(ImportBatchRow(batch_id=batch_id, row_number=row_number, client_id=client_id, row_fingerprint=fingerprint, fingerprint_version=1, key_version=ACTIVE_KEY_VERSION, outcome=outcome))
        return {"batch_id": batch_id, "created_count": created, "updated_count": updated, "skipped_count": preview["summary"]["invalid"], "already_imported_count": preview["summary"]["already_imported"], "invalid_rows": [item["row_number"] for item in preview["rows"] if item["errors"]], "source_hash": actual_hash}

    def cutover(
        self, source_path: Path, *, expected_hash: str, acknowledgements: dict[int, str], backup_path: Path
    ) -> dict:
        with self.credentials.database.session_factory() as session:
            if session.scalar(select(ImportBatch.batch_id).where(ImportBatch.final_status == "cutover_complete")):
                raise ValueError("CLIENT_STORE_ALREADY_CUT_OVER")
        result = self.commit(source_path, expected_hash=expected_hash, acknowledgements=acknowledgements)
        self.credentials.backup_to(backup_path)
        with self.credentials.database.session_factory.begin() as session:
            session.execute(
                update(ImportBatch)
                .where(ImportBatch.batch_id == result["batch_id"], ImportBatch.final_status == "completed")
                .values(final_status="cutover_complete")
            )
        return {**result, "authority": "sqlite", "backup_path": str(Path(backup_path).resolve())}
