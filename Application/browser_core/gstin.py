from __future__ import annotations

from typing import Tuple

import httpx


async def fetch_gstin_from_portal(cookies: dict) -> Tuple[str, str]:
    """Fetch GSTIN and business name from the GST portal using authenticated cookies."""
    async with httpx.AsyncClient(
        cookies=cookies,
        headers={"Referer": "https://return.gst.gov.in"},
        timeout=15.0,
    ) as client:
        resp = await client.get("https://return.gst.gov.in/services/api/ustatus")
        resp.raise_for_status()
        data = resp.json()
        gstin = str(data.get("gstin", "") or "").strip()
        business_name = str(data.get("bname", "") or "").strip()
        return gstin, business_name
