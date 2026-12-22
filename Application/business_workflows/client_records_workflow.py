from __future__ import annotations

from Application.business_records.client_records import ClientRecord


def client_display_name(client: ClientRecord | dict) -> str:
    if isinstance(client, ClientRecord):
        name = str(client.name or "").strip()
        username = str(client.username or "").strip()
    else:
        name = str(client.get("name") or "").strip()
        username = str(client.get("username") or "").strip()
    return f"{name} ({username})" if name else username
