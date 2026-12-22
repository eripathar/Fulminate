"""Compatibility boundary for the Downloads file index (SQLite implementation)."""
from Application.downloads.index.file_records import AvailabilityFileRow, IndexUnavailableError, StaleAvailabilityIndexError
from Application.downloads.index.file_locations import availability_db_path, encode_file_path_for_storage, decode_file_path_from_storage
from Application.downloads.index.find_files import get_revision, get_sync_state, read_client_rows, read_client_snapshot
from Application.downloads.index.index_database import SCHEMA_STATEMENTS
from Application.downloads.index.update_index import bump_revision, mark_deleted_paths, mark_missing_for_client_except, replace_client_rows, set_sync_state, upsert_file_rows
