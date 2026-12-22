"""Notice helpers to keep optional PDF and Local Notice AI dependencies off startup."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .notice_summarizer import OllamaNotAvailableError, summarize_folder, summarize_pdf
    from .pdf_reader import extract_pdf_content
    from .redactor import redact, redact_file, redaction_report, restore, restore_file, load_key, save_key

_EXPORTS = {
    "extract_pdf_content": ("Application.notices.pdf_reader", "extract_pdf_content"),
    "OllamaNotAvailableError": ("Application.notices.notice_summarizer", "OllamaNotAvailableError"),
    "summarize_folder": ("Application.notices.notice_summarizer", "summarize_folder"),
    "summarize_pdf": ("Application.notices.notice_summarizer", "summarize_pdf"),
    "redact": ("Application.notices.redactor", "redact"),
    "restore": ("Application.notices.redactor", "restore"),
    "save_key": ("Application.notices.redactor", "save_key"),
    "load_key": ("Application.notices.redactor", "load_key"),
    "redact_file": ("Application.notices.redactor", "redact_file"),
    "restore_file": ("Application.notices.redactor", "restore_file"),
    "redaction_report": ("Application.notices.redactor", "redaction_report"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str):
    try:
        module_name, attribute_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    from Application.modules.registry import has_module

    if not has_module("notices-ai"):
        raise AttributeError(name)
    value = getattr(import_module(module_name), attribute_name)
    return value
