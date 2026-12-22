from __future__ import annotations

import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Sequence

if TYPE_CHECKING:
    from pypdf import PdfWriter

PdfPasswordStatus = Literal["unlocked", "already_unlocked", "failed"]


@dataclass(frozen=True)
class PdfPasswordInput:
    selection_id: str
    source_path: Path
    display_name: str = ""


@dataclass(frozen=True)
class PdfPasswordResult:
    selection_id: str
    display_name: str
    status: PdfPasswordStatus
    output_path: Path | None = None
    error_code: str = ""
    message: str = ""


@dataclass(frozen=True)
class PdfPasswordBatchResult:
    results: tuple[PdfPasswordResult, ...]

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def unlocked(self) -> int:
        return sum(item.status == "unlocked" for item in self.results)

    @property
    def already_unlocked(self) -> int:
        return sum(item.status == "already_unlocked" for item in self.results)

    @property
    def failed(self) -> int:
        return sum(item.status == "failed" for item in self.results)


class _WrongPasswordError(ValueError):
    pass


def remove_pdf_passwords(
    items: Sequence[PdfPasswordInput],
    password: str,
    *,
    output_dir: Path | None,
    replace_originals: bool,
) -> PdfPasswordBatchResult:
    """Remove encryption from PDFs without depending on a UI or transport layer."""
    if not password:
        raise ValueError("A PDF password is required.")
    if not replace_originals and output_dir is None:
        raise ValueError("An output directory is required.")

    destination = output_dir.resolve() if output_dir is not None else None
    if destination is not None and not replace_originals:
        destination.mkdir(parents=True, exist_ok=True)

    results = tuple(
        _remove_one(
            item,
            password,
            output_dir=destination,
            replace_original=replace_originals,
        )
        for item in items
    )
    return PdfPasswordBatchResult(results=results)


def _remove_one(
    item: PdfPasswordInput,
    password: str,
    *,
    output_dir: Path | None,
    replace_original: bool,
) -> PdfPasswordResult:
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import PdfReadError

    raw_source = item.source_path.expanduser()
    display_name = item.display_name or raw_source.name
    try:
        _validate_source(raw_source)
        source = raw_source.resolve()
        reader = PdfReader(str(source), strict=False)
        if not reader.is_encrypted:
            if replace_original:
                return PdfPasswordResult(
                    selection_id=item.selection_id,
                    display_name=display_name,
                    status="already_unlocked",
                    output_path=source,
                    message="The PDF was already unlocked.",
                )
            target, handle = _open_unique_output(output_dir, Path(display_name).stem)
            try:
                with source.open("rb") as source_handle, handle:
                    shutil.copyfileobj(source_handle, handle, length=1024 * 1024)
                    handle.flush()
                    os.fsync(handle.fileno())
                shutil.copystat(source, target)
            except Exception:
                _remove_if_present(target)
                raise
            return PdfPasswordResult(
                selection_id=item.selection_id,
                display_name=display_name,
                status="already_unlocked",
                output_path=target,
                message="The PDF was already unlocked and was copied.",
            )

        if not reader.decrypt(password):
            raise _WrongPasswordError

        writer = PdfWriter(clone_from=reader)
        if replace_original:
            _replace_with_writer(source, writer)
            target = source
        else:
            target, handle = _open_unique_output(output_dir, Path(display_name).stem)
            try:
                with handle:
                    writer.write(handle)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                _remove_if_present(target)
                raise
        return PdfPasswordResult(
            selection_id=item.selection_id,
            display_name=display_name,
            status="unlocked",
            output_path=target,
            message="Password removed.",
        )
    except _WrongPasswordError:
        return _failure(item, display_name, "WRONG_PASSWORD", "The password did not unlock this PDF.")
    except PdfReadError:
        return _failure(item, display_name, "INVALID_PDF", "The file is not a readable PDF.")
    except FileNotFoundError:
        return _failure(item, display_name, "FILE_NOT_FOUND", "The PDF could not be found.")
    except PermissionError:
        return _failure(item, display_name, "ACCESS_DENIED", "The PDF or destination is locked or not writable.")
    except OSError:
        return _failure(item, display_name, "FILE_OPERATION_FAILED", "The PDF could not be read or written.")
    except Exception:
        return _failure(item, display_name, "PROCESSING_FAILED", "The PDF could not be unlocked.")


def _validate_source(source: Path) -> None:
    from pypdf.errors import PdfReadError

    if source.suffix.lower() != ".pdf":
        raise PdfReadError("Only PDF files are supported.")
    if source.is_symlink():
        raise PdfReadError("Symbolic links are not supported.")
    mode = source.stat().st_mode
    if not stat.S_ISREG(mode):
        raise PdfReadError("Only regular files are supported.")


def _open_unique_output(output_dir: Path | None, source_stem: str):
    if output_dir is None:
        raise ValueError("An output directory is required.")
    for index in range(1, 10_001):
        suffix = "" if index == 1 else f"_{index}"
        candidate = output_dir / f"{source_stem}_unlocked{suffix}.pdf"
        try:
            return candidate, candidate.open("xb")
        except FileExistsError:
            continue
    raise OSError("Could not allocate an output filename.")


def _replace_with_writer(source: Path, writer: PdfWriter) -> None:
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w+b",
            prefix=".fulminate-unlock-",
            suffix=".pdf",
            dir=source.parent,
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            writer.write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(source, temp_path)
        os.replace(temp_path, source)
        temp_path = None
    finally:
        if temp_path is not None:
            _remove_if_present(temp_path)


def _remove_if_present(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _failure(
    item: PdfPasswordInput,
    display_name: str,
    code: str,
    message: str,
) -> PdfPasswordResult:
    return PdfPasswordResult(
        selection_id=item.selection_id,
        display_name=display_name,
        status="failed",
        error_code=code,
        message=message,
    )
