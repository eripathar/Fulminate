"""Compatibility entry points for file discovery and Downloads matrix shaping."""
from Application.downloads.index.read_file_details import ParsedAvailabilityPath, parse_availability_path
from Application.downloads.index.build_matrix import build_download_matrix, build_group_metadata, resolve_gstin_folder, default_matrix_periods, period_to_sort_key, matrix_row_template
from Application.downloads.index.register_saved_files import sync_client_paths, upsert_event_paths, delete_event_paths
