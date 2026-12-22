from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Iterable, Optional

from loguru import logger


API_COLUMN_BY_RETURN_TYPE = {
    "GSTR1": "GSTR1_zip",
    "GSTR2A": "GSTR2A_json",
    "GSTR2B": "GSTR2B_json",
    "GSTR3B": "GSTR3B_json",
}

DOWNLOAD_COLUMN_BY_BROWSER_TARGET = {
    ("GSTR1", "zip"): "GSTR1_zip",
    ("GSTR1", "pdf"): "GSTR1_pdf",
    ("GSTR2B", "json"): "GSTR2B_json",
    ("GSTR2B", "excel"): "GSTR2B_excel",
    ("GSTR3B", "pdf"): "GSTR3B_pdf",
    ("GSTR3B", "sysgen_pdf"): "GSTR3B_sysgen_pdf",
    ("GSTR2X", "pdf"): "GSTR2X_pdf",
    ("ECL", "csv"): "ECL",
    ("ECrL", "csv"): "ECRL",
    ("ECRR", "csv"): "ECRR",
}


def item_key(period: str, column_key: str) -> str:
    return f"{str(period or '').strip()}:{str(column_key or '').strip()}"


def item_return_label(column_key: str) -> str:
    return str(column_key or "").split("_", 1)[0].upper()


@dataclass(frozen=True)
class DownloadItemSpec:
    period: str
    column_key: str

    @property
    def key(self) -> str:
        return item_key(self.period, self.column_key)


class DownloadItemTracker:
    def __init__(
        self,
        specs: Iterable[DownloadItemSpec],
        *,
        update_callback: Optional[Callable[[Dict[str, Dict[str, object]]], None]] = None,
    ) -> None:
        self._update_callback = update_callback
        self._items: Dict[str, Dict[str, object]] = {}
        for spec in specs:
            self._items[spec.key] = {
                "item": spec.key,
                "period": spec.period,
                "column_key": spec.column_key,
                "status": "queued",
                "attempt": 0,
                "source": "",
                "message": "",
                "error": "",
            }

    def _emit(self) -> None:
        if callable(self._update_callback):
            self._update_callback(self.snapshot())

    def snapshot(self) -> Dict[str, Dict[str, object]]:
        return {key: dict(value) for key, value in self._items.items()}

    def ensure(self, period: str, column_key: str) -> str:
        key = item_key(period, column_key)
        self._items.setdefault(
            key,
            {
                "item": key,
                "period": period,
                "column_key": column_key,
                "status": "queued",
                "attempt": 0,
                "source": "",
                "message": "",
                "error": "",
            },
        )
        return key

    def _log(self, *, column_key: str, period: str, source: str, status: str, detail: str = "") -> None:
        parts = [
            "[DOWNLOAD]",
            f"[{item_return_label(column_key)}]",
            f"[{period}]",
            f"[{str(source or 'unknown').upper()}]",
            f"[{str(status or '').upper()}]",
        ]
        if detail:
            parts.append(f"[{detail}]")
        logger.info("".join(parts))

    def start(self, period: str, column_key: str, *, source: str, message: str = "") -> None:
        key = self.ensure(period, column_key)
        item = self._items[key]
        item["status"] = "running"
        item["attempt"] = int(item.get("attempt", 0) or 0) + 1
        item["source"] = source
        item["message"] = message
        item["error"] = ""
        self._log(column_key=column_key, period=period, source=source, status="running")
        self._emit()

    def pending(self, period: str, column_key: str, *, source: str, message: str = "") -> None:
        key = self.ensure(period, column_key)
        item = self._items[key]
        item["status"] = "pending"
        item["source"] = source
        item["message"] = message
        item["error"] = ""
        self._log(column_key=column_key, period=period, source=source, status="pending")
        self._emit()

    def skip(self, period: str, column_key: str, *, source: str, message: str = "") -> None:
        key = self.ensure(period, column_key)
        item = self._items[key]
        item["status"] = "skipped"
        item["source"] = source
        item["message"] = message
        item["error"] = ""
        self._log(column_key=column_key, period=period, source=source, status="skipped")
        self._emit()

    def succeed(self, period: str, column_key: str, *, source: str, message: str = "") -> None:
        key = self.ensure(period, column_key)
        item = self._items[key]
        item["status"] = "success"
        item["source"] = source
        item["message"] = message
        item["error"] = ""
        self._log(column_key=column_key, period=period, source=source, status="success")
        self._emit()

    def fail(self, period: str, column_key: str, *, source: str, error: str) -> None:
        key = self.ensure(period, column_key)
        item = self._items[key]
        item["status"] = "failed"
        item["source"] = source
        item["error"] = str(error or "Download failed without an error message.")
        item["message"] = item["error"]
        detail = item["error"].splitlines()[0][:80]
        self._log(column_key=column_key, period=period, source=source, status="fail", detail=detail)
        self._emit()
