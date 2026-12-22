from __future__ import annotations

import re


_COMMAND = re.compile(r"file\s+gstr\s*1\s+nil\s+return", re.IGNORECASE)


def is_file_gstr1_nil_return_command(text: str) -> bool:
    """Match only the approved command, allowing case and whitespace differences."""
    return bool(_COMMAND.fullmatch(str(text or "").strip()))
