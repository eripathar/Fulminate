"""Custom exceptions for GSTR return parsing."""

from __future__ import annotations


class GSTRParseError(Exception):
    """Base exception for all GSTR parsing errors."""
    pass


class InvalidGSTR1ZipError(GSTRParseError):
    """Raised when a GSTR-1 ZIP file is corrupt, missing JSON, or has invalid structure."""
    
    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(message)


class InvalidGSTR2BJsonError(GSTRParseError):
    """Raised when a GSTR-2B JSON file is malformed or has invalid structure."""
    
    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(message)


class InvalidGSTR3BJsonError(GSTRParseError):
    """Raised when a GSTR-3B JSON file is malformed or has invalid structure."""
    
    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(message)


class GSTINMismatchError(GSTRParseError):
    """Raised when file GSTIN doesn't match expected GSTIN."""
    
    def __init__(self, expected: str, found: str, path: str = ""):
        self.expected = expected
        self.found = found
        self.path = path
        super().__init__(f"GSTIN mismatch: expected {expected}, found {found}")


class PeriodExtractionError(GSTRParseError):
    """Raised when period cannot be extracted from file content."""
    
    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(message)


class InvalidPDFError(GSTRParseError):
    """Raised when a PDF file is invalid or cannot be parsed."""
    
    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(message)
