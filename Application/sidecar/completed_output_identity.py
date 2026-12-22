"""Capture declared file identity before a shared job becomes complete."""
import hashlib
from pathlib import Path


def capture_outputs(paths):
    records = {}
    for value in dict.fromkeys(str(path) for path in paths if path):
        path = Path(value)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            info = path.stat()
        records[str(path)] = (info.st_size, digest)
    return records


def verify_completed_output(job, entry):
    if job.get("completed_output_identity", {}).get(str(entry.path)) != (entry.byte_size, entry.sha256):
        from Application.sidecar.remote_permissions import TransferError
        raise TransferError("The completed output changed or is unavailable. Run the operation again.")
