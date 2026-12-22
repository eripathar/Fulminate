"""Processing subpackage.

Contains data-processing, analysis, reconciliation, export, and I/O modules
that were previously loose at the Application root level.

Submodules
----------
download_io       -- File-save, period-extraction, and PDF-identity helpers
clients          -- Client identity and GSTIN-folder naming helpers
ingestion         -- Shared file registry, period grouping, split detection, and parser adapters
derive            -- Safe helper-field generation on parser-locked DataFrames
conso             -- GSTR consolidation entrypoints (GSTR1/GSTR2B)
parsers           -- Return, E-Way Bill, and E-Invoice parsers
reco              -- Reconciliation packages, including GSTR-1 vs 3B, purchase-vs-2B, shared helpers, and GSTR1-EWB-EINV loaders/rules
validation        -- Split GSTR validation packages, including PDF-vs-ZIP artifacts/models/rows
exporters         -- Split workbook/export implementations, including GSTR1-EWB-EINV workbook builder
pdf_merge         -- Backend-only PDF merge helpers for downloaded return PDFs
refund_inverted   -- Inverted-duty refund calculation workbook
"""
