"""Shared stored-notice read; adapters retain their protocol scope checks."""
from __future__ import annotations

import asyncio


async def list_saved_notices(*, clients, repository, client_id: str, query, cursor: str = ""):
    # Both UI and MCP use the same saved-client validation before repository access.
    client = await clients.by_id(client_id)
    page = await asyncio.to_thread(repository.list_notices, client.client_id, query, cursor)
    return client, page
