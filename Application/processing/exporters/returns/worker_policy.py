from __future__ import annotations

import os


def max_workers_for(count: int, default_threads: int) -> int:
    if count <= 1:
        return 1
    env = os.getenv("GSTR_EXPORT_THREADS")
    if env:
        try:
            return max(1, min(int(env), count))
        except Exception:
            pass
    try:
        return max(1, min(int(default_threads), count))
    except Exception:
        return min(4, count)
