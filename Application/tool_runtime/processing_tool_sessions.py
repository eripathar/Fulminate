"""Current-app ownership of tool processing runs; business jobs stay shared."""
from dataclasses import dataclass

TERMINAL_SESSION_LIMIT = 50


@dataclass
class OwnedProcessing:
    source: str
    principal_id: str
    client_id: str
    operation: object


class ProcessingSessions:
    def __init__(self):
        self.entries: dict[str, OwnedProcessing] = {}

    def add(self, record, client_id: str, operation) -> None:
        terminal = [task_id for task_id, entry in self.entries.items()
                    if getattr(entry.operation, "status", "") in {"completed", "failed", "cancelled"}]
        for task_id in terminal[:-TERMINAL_SESSION_LIMIT]:
            self.entries.pop(task_id)
        self.entries[record.task_id] = OwnedProcessing(record.source, record.principal_id, client_id, operation)

    def owned(self, record, operation_id: str, client_id: str):
        entry = self.entries.get(operation_id)
        if (record is None or entry is None or record.source != entry.source
                or record.principal_id != entry.principal_id or client_id != entry.client_id):
            raise LookupError("This processing operation is unavailable. Start it again if Fulminate restarted.")
        return entry.operation
