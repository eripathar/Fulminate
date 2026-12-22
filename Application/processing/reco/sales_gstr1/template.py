from __future__ import annotations

from pathlib import Path

from Application.processing.reco.common.register_import import (
    SALES_REGISTER_IMPORT,
    generate_register_template,
)


def generate_sales_register_template(path: Path) -> Path:
    return generate_register_template(Path(path), SALES_REGISTER_IMPORT)


__all__ = ["generate_sales_register_template"]
