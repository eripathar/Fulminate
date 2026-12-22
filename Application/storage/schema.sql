-- Database-agnostic-ish schema for storing raw downloaded return payloads.
-- Intended to be portable to other engines with minimal type tweaks.

CREATE TABLE IF NOT EXISTS gstr_return_files (
    record_id      VARCHAR PRIMARY KEY,

    gstin          VARCHAR NOT NULL,
    gstin_folder   VARCHAR,
    fy             VARCHAR,
    period         VARCHAR NOT NULL,  -- MMYYYY
    return_type    VARCHAR NOT NULL,  -- GSTR1 / GSTR2B / GSTR3B
    file_format    VARCHAR NOT NULL,  -- zip / json
    part_no        INTEGER,

    sha256         VARCHAR NOT NULL,
    file_name      VARCHAR,
    source_path    TEXT,
    source         VARCHAR,
    downloaded_at  TIMESTAMP,
    ingested_at    TIMESTAMP
);

-- Payload storage: keep as separate table so metadata queries stay light.
CREATE TABLE IF NOT EXISTS gstr_return_payloads (
    record_id    VARCHAR PRIMARY KEY,
    payload_blob BLOB,
    payload_text TEXT
);

-- Simple indices (engines may ignore or require syntax tweaks).
CREATE INDEX IF NOT EXISTS idx_gstr_files_key
    ON gstr_return_files (gstin, return_type, period);

CREATE INDEX IF NOT EXISTS idx_gstr_files_downloaded
    ON gstr_return_files (downloaded_at);
