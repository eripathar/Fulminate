"""Bounded PDF validation reuse for one operation; never persisted."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from threading import RLock
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from .validate_files import ValidatedFile

MAX_PDF_VALIDATIONS = 256


class _PdfValidations:
    def __init__(self) -> None:
        self.results: OrderedDict[tuple, "ValidatedFile"] = OrderedDict()
        self.lock = RLock()
        self.closed = False

    def get(self, key: tuple) -> "ValidatedFile | None":
        with self.lock:
            result = self.results.get(key) if not self.closed else None
            return replace(result) if result is not None else None

    def put(self, key: tuple, result: "ValidatedFile") -> None:
        with self.lock:
            if self.closed:
                return
            self.results[key] = replace(result)
            while len(self.results) > MAX_PDF_VALIDATIONS:
                self.results.popitem(last=False)

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.results.clear()


_validations: ContextVar[_PdfValidations | None] = ContextVar("pdf_validations", default=None)


def current_pdf_validations() -> _PdfValidations | None:
    return _validations.get()


@contextmanager
def pdf_validation_scope() -> Iterator[None]:
    """Share successful checks with child tasks/threads, then release them."""
    if _validations.get() is not None:
        yield
        return
    cache = _PdfValidations()
    token = _validations.set(cache)
    try:
        yield
    finally:
        cache.close()
        _validations.reset(token)
