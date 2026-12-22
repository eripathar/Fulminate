from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Iterable

from Application.path_layout import consos_dir, raw_return_type_dir
from Application.downloads.index.source_locations import source_location
from Application.processing.conso.sysgen_preflight import preflight_sysgen
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.periods import period_to_fy
from Application.processing.parsers.sysgen_preparation import PREPARATION
from Application.processing.parsers.sysgen_record import SourceSnapshot, is_sysgen_filename
from Application.processing.reco.three_b_sources import ResolvedReturnFile, resolve_three_b_reco_sources


class ConsoSourceWorkspace:
    """Build a run-scoped canonical source tree for temporary Conso overrides."""

    def __init__(
        self,
        *,
        base_dir: Path,
        gstin_folder: str,
        periods: list[str],
        return_type: str,
        gstr1_paths: Iterable[Path] = (),
        gstr1_pdf_paths: Iterable[Path] = (),
        gstr2b_paths: Iterable[Path] = (),
        gstr3b_paths: Iterable[Path] = (),
        cancelled=lambda: False,
    ) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.gstin_folder = gstin_folder
        self.periods = list(periods)
        self.return_type = return_type
        supplied = {
            "gstr1": list(gstr1_paths),
            "gstr1_pdf": list(gstr1_pdf_paths),
            "gstr2b": list(gstr2b_paths),
            "gstr3b": list(gstr3b_paths),
        }
        self.has_overrides = any(supplied.values())
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        self._override_paths: dict[str, list[Path]] = {key: [] for key in supplied}
        self._sysgen_overrides: dict[str, Path] = {}

        if not self.has_overrides:
            self.root = self.base_dir
            return

        self._temporary = tempfile.TemporaryDirectory(prefix="fulminate-conso-")
        self.root = Path(self._temporary.name).resolve()
        override_dir = self.root / "_overrides"
        override_dir.mkdir(parents=True, exist_ok=True)
        for kind, paths in supplied.items():
            for index, raw_path in enumerate(paths, start=1):
                source = Path(raw_path).expanduser().resolve()
                if not source.is_file():
                    raise ValueError(f"Selected Conso source was not found: {source.name}")
                target = override_dir / kind / f"{index:03d}" / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                if return_type in {"GSTR2B", "GSTR3B"} and kind == "gstr3b" and source.suffix.lower() == ".pdf":
                    snapshot = SourceSnapshot.read(source)
                    facts = None
                    if source.is_relative_to(self.base_dir / self.gstin_folder):
                        location = source_location(source, self.base_dir)
                        if location is not None and location[2] == "GSTR3B":
                            facts = PREPARATION.store.lookup(source, snapshot).facts
                    if facts is None:
                        facts = PREPARATION.prepare(source, snapshot, action="conso_override", cancelled=cancelled)
                    if facts.kind == "sysgen":
                        if not facts.matches(extract_gstin_from_folder(self.gstin_folder), ""):
                            raise ValueError("The SysGen PDF belongs to another client or has no return period.")
                        if facts.period in self._sysgen_overrides:
                            raise ValueError("Choose only one SysGen override per period.")
                        target = target.with_name(f"sysgen_{facts.period}_{target.name}")
                        target.write_bytes(snapshot.content)
                        PREPARATION.store.publish(target, snapshot, facts)
                        self._sysgen_overrides[facts.period] = target
                        if return_type == "GSTR3B":
                            continue
                    else:
                        target.write_bytes(snapshot.content)
                else:
                    shutil.copy2(source, target)
                self._override_paths[kind].append(target)
        self.refresh()

    def refresh(self) -> None:
        if not self.has_overrides:
            return
        client_root = self.root / self.gstin_folder
        if client_root.exists():
            shutil.rmtree(client_root)

        sources = resolve_three_b_reco_sources(
            base_dir=self.base_dir,
            gstin_folder=self.gstin_folder,
            periods=self.periods,
            gstr1_paths=self._override_paths["gstr1"],
            gstr1_pdf_paths=self._override_paths["gstr1_pdf"],
            gstr2b_paths=self._override_paths["gstr2b"],
            gstr3b_paths=self._override_paths["gstr3b"],
            prefer_sysgen_pdf=self.return_type == "GSTR2B",
            conso_sysgen_lookup=self.return_type == "GSTR2B",
            conso_filed_pdf_only=self.return_type == "GSTR3B",
        )

        if self.return_type == "GSTR1":
            for period, source in sources.gstr1_lines.items():
                self._copy(period, "GSTR1", [source.path])
            for period, source in sources.gstr1_pdfs.items():
                self._copy(period, "GSTR1", [source.path])
        elif self.return_type == "GSTR2B":
            for period, paths in sources.gstr2b_sets.items():
                self._copy(period, "GSTR2B", paths)
            self._copy_three_b_sources(sources.gstr3b, sources.gstr3b_json_fallback)
        else:
            primary = {
                period: source
                for period, source in sources.gstr3b.items()
                if not (
                    period in sources.gstr3b_json_fallback
                    and sources.gstr3b_json_fallback[period].origin == "import"
                    and source.origin != "import"
                )
            }
            self._copy_three_b_sources(primary, sources.gstr3b_json_fallback)
            remaining = [period for period in self.periods if period not in self._sysgen_overrides]
            if remaining:
                for period, record in preflight_sysgen(self.base_dir, self.gstin_folder, remaining).items():
                    self._copy(period, "GSTR3B", [record.path])
            for period, path in self._sysgen_overrides.items():
                if period in self.periods:
                    self._copy(period, "GSTR3B", [path])

    def extend_periods(self, periods: Iterable[str]) -> None:
        """Add periods discovered during amendment staging and rebuild overrides."""
        additions = [str(period) for period in periods if str(period) not in self.periods]
        if additions:
            self.periods.extend(additions)
            self.refresh()

    def publish_result(self, result: dict[str, Any]) -> dict[str, Any]:
        if not self.has_overrides:
            return result
        raw_output = str(result.get("output_path") or "").strip()
        if not raw_output:
            return result
        source = Path(raw_output).resolve()
        try:
            source.relative_to(self.root)
        except ValueError:
            return result
        if not source.is_file():
            return result

        output_dir = consos_dir(self.base_dir, self.gstin_folder)
        output_dir.mkdir(parents=True, exist_ok=True)
        destination = self._next_destination(output_dir, source.name)
        shutil.move(str(source), str(destination))
        published = dict(result)
        published["output_path"] = str(destination)
        published["source_desc"] = "temporary override + existing downloads"
        return published

    def cleanup(self) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None

    def _copy_three_b_sources(
        self,
        primary: dict[str, ResolvedReturnFile],
        json_fallback: dict[str, ResolvedReturnFile],
    ) -> None:
        for period, source in primary.items():
            self._copy(period, "GSTR3B", [source.path])
        for period, source in json_fallback.items():
            if period not in primary or primary[period].path != source.path:
                self._copy(period, "GSTR3B", [source.path])

    def _copy(self, period: str, return_type: str, paths: Iterable[Path]) -> None:
        target_dir = raw_return_type_dir(self.root, self.gstin_folder, period_to_fy(period), return_type)
        target_dir.mkdir(parents=True, exist_ok=True)
        for index, raw_path in enumerate(paths, start=1):
            source = Path(raw_path).resolve()
            name = source.name if period in source.name else f"{period}_{source.name}"
            target = target_dir / name
            if target.exists() and target.resolve() != source:
                target = target_dir / f"{target.stem}_{index}{target.suffix}"
            if return_type == "GSTR3B" and is_sysgen_filename(source):
                snapshot = SourceSnapshot.read(source)
                record = PREPARATION.store.lookup(source, snapshot)
                target.write_bytes(snapshot.content)
                if record.facts is not None:
                    PREPARATION.store.publish(target, snapshot, record.facts)
            else:
                shutil.copy2(source, target)

    @staticmethod
    def _next_destination(output_dir: Path, filename: str) -> Path:
        candidate = output_dir / filename
        if not candidate.exists():
            return candidate
        match = re.match(r"^(.*?)(\d{3})(\.xlsx)$", filename, flags=re.IGNORECASE)
        prefix = match.group(1) if match else f"{Path(filename).stem} "
        suffix = match.group(3) if match else Path(filename).suffix
        sequence = int(match.group(2)) + 1 if match else 2
        while True:
            candidate = output_dir / f"{prefix}{sequence:03d}{suffix}"
            if not candidate.exists():
                return candidate
            sequence += 1


__all__ = ["ConsoSourceWorkspace"]
