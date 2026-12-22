from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

from Incometax.errors import full_exception_detail
from Incometax.models import IncomeTaxDownloadedFile


def convert_26as_pdf_to_excel(*args, **kwargs):
    from Incometax.form26as_parser import convert_26as_pdf_to_excel as implementation

    return implementation(*args, **kwargs)


def schedule_26as_excel(ctx: Any, pdf_file: IncomeTaxDownloadedFile) -> None:
    if pdf_file.path.suffix.lower() != ".pdf":
        return
    if not getattr(ctx, "prefill_files", []):
        logger.info("Income Tax 26AS: Excel generation skipped because Prefill JSON is not available in this run.")
        return

    async def _convert() -> list[IncomeTaxDownloadedFile]:
        try:
            output_path = await asyncio.to_thread(
                convert_26as_pdf_to_excel,
                pdf_file.path,
                None,
                ctx.pan,
                ctx.assessment_year,
            )
            logger.info("Income Tax 26AS: Excel generated {}", output_path.name)
            return [
                IncomeTaxDownloadedFile(
                    kind="26as_excel",
                    filename=output_path.name,
                    path=output_path,
                )
            ]
        except Exception as exc:
            logger.warning("Income Tax 26AS: Excel generation skipped: {}", full_exception_detail(exc))
            return []

    ctx.post_processing_tasks.append(asyncio.create_task(_convert()))
