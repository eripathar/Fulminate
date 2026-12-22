from __future__ import annotations

from Incometax.models import IncomeTaxDownloadedFile


def safe_exception_detail(exc: BaseException) -> str:
    text = str(exc or "").lower()
    if "target page, context or browser has been closed" in text:
        return "browser page or context was closed"
    if "timeout" in text:
        return "portal element timed out"
    if "strict mode violation" in text:
        return "portal selector matched multiple elements"
    if "navigation" in text and ("interrupted" in text or "destroyed" in text):
        return "portal navigation replaced the page"
    if "detached" in text:
        return "portal element changed during the action"
    return "Playwright portal action failed"


def full_exception_detail(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__


class IncomeTaxStageError(RuntimeError):
    def __init__(self, stage: str, cause: BaseException) -> None:
        super().__init__(stage)
        self.stage = str(stage or "processing the portal")
        self.safe_detail = safe_exception_detail(cause)
        self.browser_closed = self.safe_detail == "browser page or context was closed"


class IncomeTaxPartialDownloadError(RuntimeError):
    def __init__(self, message: str, files: list[IncomeTaxDownloadedFile]) -> None:
        super().__init__(message)
        self.files = list(files)
