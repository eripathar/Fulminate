"""Annual GSTR-9 Table 8A versus GSTR-2B reconciliation."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .service import prepare_8a_vs_2b_service, run_8a_vs_2b_service

__all__ = ["prepare_8a_vs_2b_service", "run_8a_vs_2b_service"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        # The parser imports the adapter, and the service imports the parser.
        from . import service

        return getattr(service, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
