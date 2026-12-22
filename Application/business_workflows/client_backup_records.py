"""Restore backup client records through the ordinary credential service guards."""
from __future__ import annotations

import io
import re

from Application.credentials.service import CredentialService


class ClientBackupError(ValueError):
    pass


def restore_clients(service: CredentialService, workbook: bytes, client_ids: set[str], update_credentials: bool,
                    segments_by_client: dict[str, list[str]] | None = None) -> dict[str, int]:
    from openpyxl import load_workbook

    created = updated = skipped = 0
    book = load_workbook(io.BytesIO(workbook), read_only=True, data_only=True)
    try:
        sheet = book["Clients"]
        headers = [str(cell.value or "") for cell in sheet[1]]
        rows = [dict(zip(headers, values)) for values in sheet.iter_rows(min_row=2, values_only=True)]
        ids = [str(row.get("client_id") or "") for row in rows]
        if (len(ids) != len(set(ids)) or set(ids) != client_ids
                or any(not re.fullmatch(r"cl_[0-9a-f]{32}", value) for value in ids)
                or any(not str(row.get("Name") or "").strip() for row in rows)):
            raise ClientBackupError("Backup client records do not match the manifest or contain invalid IDs or names.")
        segments_by_client = segments_by_client or {}
        if any(not isinstance(names, list) or any(not isinstance(name, str) or not name.strip() for name in names)
               for names in segments_by_client.values()):
            raise ClientBackupError("Backup segment names are invalid.")
        for row in rows:
            client_id = str(row.get("client_id") or "")
            portals = []
            if update_credentials:
                for portal, username_key, password_key, identifier_key in (("GST", "GST_username", "GST_password", "GSTIN"), ("IT", "IT_login", "IT_pwd", "PAN"), ("TDS", "IT_TDS_login", "IT_TDS_pwd", "TAN")):
                    username, password, identifier = (str(row.get(key) or "") for key in (username_key, password_key, identifier_key))
                    if not any((username, password, identifier)):
                        continue
                    if not all((username.strip(), password, identifier.strip())):
                        skipped += 1; continue
                    portals.append(dict(portal_type=portal, username=username, password=password, identifier_value=identifier.upper()))
            try: current = service.get_client(client_id)
            except KeyError:
                service.create_client_bundle(client_id=client_id, name=str(row["Name"]),
                    mobile=str(row.get("Mobile") or ""), email=str(row.get("Email") or ""),
                    segments=segments_by_client.get(client_id, str(row.get("segments") or "").split(",")), portals=portals)
                created += 1; updated += len(portals)
                continue
            existing = {item["portal_type"]: item for item in current["logins"]}
            for portal in portals:
                login = existing.get(portal["portal_type"])
                if login is None:
                    service.add_login(client_id=client_id, **portal)
                elif login["identifier_value"].upper() != portal["identifier_value"]:
                    skipped += 1; continue
                else:
                    service.update_login(login["login_id"], expected_record_version=login["record_version"],
                        username=portal["username"], identifier_value=portal["identifier_value"], password=portal["password"])
                updated += 1
    finally:
        book.close()
    return {"clients_created": created, "credential_updates": updated, "credential_skipped": skipped}

