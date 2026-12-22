"""Schema checks; source-write-free startup inspection validates a private copy."""
from pathlib import Path
from contextlib import closing
import sqlite3
from stat import S_ISREG


class DatabaseValidationError(ValueError):
    """A fixed diagnostic safe to display in local recovery."""

    def __init__(self, problem: str, guidance: str):
        self.problem = problem
        self.guidance = guidance
        super().__init__(f"{problem} {guidance}")


RESTORE = "Restore the original database and matching credential key, or contact support."


def validate_existing_database(path: Path) -> None:
    try:
        metadata = path.stat()
        if not S_ISREG(metadata.st_mode):
            raise DatabaseValidationError("The account database path does not point to a file.", RESTORE)
        if metadata.st_size == 0:
            raise DatabaseValidationError(
                "The account database file is empty.",
                "Run recovery from the Windows profile where you normally use Fulminate. "
                "If you are already using that profile, restore the original database and its matching credential key.",
            )
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            validate_connection(connection)
    except FileNotFoundError:
        raise DatabaseValidationError("The account database is missing.", RESTORE) from None
    except PermissionError:
        raise DatabaseValidationError("Access to the account database was denied.", "Check local permissions.") from None
    except OSError:
        raise DatabaseValidationError("The account database could not be accessed.", "Check local storage and permissions.") from None
    except sqlite3.Error as error:
        # Extended SQLite result codes retain the primary code in the low byte.
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code == sqlite3.SQLITE_NOTADB:
            problem, guidance = "The account database is not a valid SQLite file.", RESTORE
        elif code == sqlite3.SQLITE_CORRUPT:
            problem, guidance = "The account database failed its integrity check.", RESTORE
        elif code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            problem, guidance = "The account database is in use.", "Close Fulminate and run recovery again."
        elif code in (sqlite3.SQLITE_PERM, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN):
            problem, guidance = "The account database could not be opened safely.", "Check local storage and permissions."
        else:
            problem, guidance = "The account database could not be read safely.", "Check local storage or contact support."
        raise DatabaseValidationError(problem, guidance) from None


def validate_connection(connection: sqlite3.Connection) -> None:
    result = connection.execute("PRAGMA quick_check").fetchone()
    if result != ("ok",):
        raise DatabaseValidationError("The account database failed its integrity check.", RESTORE)
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required_tables = {
        "alembic_version", "credential_key_state", "app_users", "app_sessions",
        "app_user_client_grants", "app_user_segment_grants",
    }
    if not required_tables.issubset(tables):
        raise DatabaseValidationError("The account database is missing required tables.", RESTORE)
    revision_columns = {row[1] for row in connection.execute("PRAGMA table_info(alembic_version)")}
    if "version_num" not in revision_columns:
        raise DatabaseValidationError("The account database is missing required schema fields.", RESTORE)
    versions = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    if versions != [("0001_initial",)]:
        raise DatabaseValidationError("The account database schema version is unsupported by this build.", RESTORE)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_users)")}
    if "must_change_password" not in columns:
        raise DatabaseValidationError("The account database is missing required schema fields.", RESTORE)
