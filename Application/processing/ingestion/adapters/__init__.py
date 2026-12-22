"""Thin adapters that bridge download roots and legacy parser functions."""

from .parsers import (
    parse_gstr1_period_records,
    parse_gstr2b_period_records,
    parse_gstr3b_period_records,
)
from .returns import registry_from_downloads

__all__ = [
    "parse_gstr1_period_records",
    "parse_gstr2b_period_records",
    "parse_gstr3b_period_records",
    "registry_from_downloads",
]
