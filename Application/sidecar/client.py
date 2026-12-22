from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from Application.sidecar.config import resolve_sidecar_address, sidecar_base_url
from Application.sidecar.runner import start_sidecar, stop_sidecar


class SidecarClient:
    def __init__(self, base_url: str | None = None):
        resolved_base_url = str(base_url or sidecar_base_url()).rstrip("/")
        self._base = resolved_base_url
        self._client = httpx.AsyncClient(base_url=self._base, timeout=30.0)
        self.session_id: Optional[str] = None
        self._proc = None
        self._owns_process = False
        self._address = self._resolve_address()

    def _resolve_address(self):
        parsed = urlparse(self._base)
        host = parsed.hostname or resolve_sidecar_address().host
        port = parsed.port or resolve_sidecar_address().port
        return resolve_sidecar_address(host=host, port=port)

    async def __aenter__(self) -> "SidecarClient":
        await self.ensure_server()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def ensure_server(self) -> None:
        try:
            resp = await self._client.get("/openapi.json", timeout=3.0)
            if resp.status_code == 200:
                return
        except Exception:
            pass

        self._proc = start_sidecar(host=self._address.host, port=self._address.port)
        self._owns_process = True
        for _ in range(20):
            try:
                resp = await self._client.get("/openapi.json", timeout=3.0)
                if resp.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.25)
        raise RuntimeError(f"Sidecar failed to start on {self._base}")

    async def create_session(
        self,
        username: str,
        password: str,
        download_dir: str,
        browser_choice: str = "pw",
        use_system_edge: bool = False,
    ) -> Dict[str, Any]:
        resp = await self._client.post(
            "/session/create",
            json={
                "username": username,
                "password": password,
                "download_dir": str(download_dir),
                "browser_choice": str(browser_choice or "pw"),
                "use_system_edge": bool(use_system_edge),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        self.session_id = str(data.get("session_id") or "")
        return data

    async def login(self) -> Dict[str, Any]:
        if not self.session_id:
            raise RuntimeError("No sidecar session created")
        resp = await self._client.post("/session/login", json={"session_id": self.session_id})
        resp.raise_for_status()
        return resp.json()

    async def start_download(
        self,
        periods: List[str],
        browser_downloads: List[List[str]],
        api_return_types: List[str],
    ) -> str:
        if not self.session_id:
            raise RuntimeError("No sidecar session created")
        resp = await self._client.post(
            "/download/start",
            json={
                "session_id": self.session_id,
                "periods": periods,
                "browser_downloads": browser_downloads,
                "api_return_types": api_return_types,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data.get("job_id") or "")

    async def poll_job(self, job_id: str, interval: float = 2.0) -> Dict[str, Any]:
        while True:
            data = await self.get_job_status(job_id)
            if data.get("status") in ("done", "error", "stopped"):
                return data
            await asyncio.sleep(interval)

    async def get_job_status(self, job_id: str) -> Dict[str, Any]:
        resp = await self._client.get(f"/download/status/{job_id}")
        resp.raise_for_status()
        return resp.json()

    async def stop_job(self, job_id: str) -> Dict[str, Any]:
        resp = await self._client.post(f"/download/stop/{job_id}")
        resp.raise_for_status()
        return resp.json()

    async def close(self) -> None:
        try:
            await self._client.aclose()
        finally:
            if self._owns_process and self._proc is not None:
                stop_sidecar(self._proc)
                self._proc = None
                self._owns_process = False
