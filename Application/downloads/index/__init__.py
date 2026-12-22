"""Client catalog for original GST returns, ledgers, EWB and E-Invoice files.

Purchase/sales books and other accounting-register inputs are deliberately outside
this SQLite catalog; their existing workflows own their storage and imports.
Only file metadata is stored here, never parsed return payloads or invoice rows(yet).
"""
