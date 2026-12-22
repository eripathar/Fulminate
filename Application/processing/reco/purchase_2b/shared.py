"""Transition shim for legacy shared helpers plus the non-legacy template helper."""

from .v1_deprecated.shared import *  # noqa: F401,F403
from .template import generate_purchase_register_template

__all__ = [name for name in globals() if not name.startswith("_")]
