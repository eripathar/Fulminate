from __future__ import annotations

from pathlib import Path

from Application.processing.reco.common.register_import import (
    RANDOM_REGISTER_IMPORT,
    generate_register_template,
)


def generate_random_register_template(path: Path) -> Path:
    return generate_register_template(Path(path), RANDOM_REGISTER_IMPORT)


__all__ = ["generate_random_register_template"]
