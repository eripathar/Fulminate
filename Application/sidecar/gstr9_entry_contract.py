"""Exact host-only workbook entry points shared by startup admission gates."""

GSTR9_ENTRY_ROUTES = frozenset({
    ("POST", "/api/gstr9-workbook/upload"),
})
