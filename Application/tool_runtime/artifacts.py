from __future__ import annotations

from dataclasses import dataclass
from difflib import get_close_matches
from typing import Iterable


@dataclass(frozen=True)
class ReturnArtifact:
    key: str
    display_name: str
    return_form: str
    file_format: str
    aliases: tuple[str, ...]
    required_module: str = "download-pw"


RETURN_ARTIFACTS: tuple[ReturnArtifact, ...] = (
    ReturnArtifact("gstr1_zip", "GSTR 1 Zip", "GSTR1", "zip", ("gstr1", "gstr 1", "1 zip")),
    ReturnArtifact("gstr1_pdf", "GSTR 1 Pdf", "GSTR1", "pdf", ("gstr1 pdf", "gstr 1 pdf")),
    ReturnArtifact("gstr2a_json", "GSTR 2A Json", "GSTR2A", "json", ("2a", "gstr2a", "gstr 2a")),
    ReturnArtifact("gstr2b_json", "GSTR 2B Json", "GSTR2B", "json", ("2b", "gstr2b", "gstr 2b", "2b json")),
    ReturnArtifact("gstr2b_excel", "GSTR 2B Excel", "GSTR2B", "xlsx", ("2b excel", "2b xlsx")),
    ReturnArtifact("gstr3b_json", "GSTR 3B Json", "GSTR3B", "json", ("3b json", "gstr3b json")),
    ReturnArtifact("gstr3b_pdf", "GSTR 3B Pdf", "GSTR3B", "pdf", ("3b", "gstr3b", "3b pdf", "gstr3b pdf")),
    ReturnArtifact(
        "gstr3b_sysgen_pdf",
        "Sysgen GSTR 3B Pdf",
        "GSTR3B",
        "pdf",
        ("3b sysgen", "gstr3b sysgen", "system generated 3b"),
    ),
    ReturnArtifact("ecl", "Electronic Cash Ledger", "ECL", "csv", ("cash ledger", "ecl"), "ledgers"),
    ReturnArtifact("ecrl", "Electronic Credit Ledger", "ECRL", "csv", ("credit ledger", "ecrl"), "ledgers"),
    ReturnArtifact("ecrr", "Electronic Credit Reversal and Reclaim", "ECRR", "csv", ("reversal reclaim", "ecrr"), "ledgers"),
)

_BY_KEY = {artifact.key: artifact for artifact in RETURN_ARTIFACTS}
RETURN_ARTIFACT_KEYS = tuple(artifact.key for artifact in RETURN_ARTIFACTS)
GST_RETURN_ARTIFACT_KEYS = tuple(
    artifact.key for artifact in RETURN_ARTIFACTS if artifact.return_form.startswith("GSTR")
)


def normalize_return_artifact_text(value: object) -> str:
    return " ".join(str(value or "").strip().lower().replace("-", " ").replace("_", " ").split())


def get_return_artifact(key: str) -> ReturnArtifact | None:
    return _BY_KEY.get(str(key or "").strip().lower())


def resolve_return_artifact(text: str) -> ReturnArtifact | None:
    normalized = normalize_return_artifact_text(text)
    compact = normalized.replace(" ", "")
    for artifact in RETURN_ARTIFACTS:
        candidates = (artifact.key, *artifact.aliases)
        if any(
            normalized == normalize_return_artifact_text(candidate)
            or compact == normalize_return_artifact_text(candidate).replace(" ", "")
            for candidate in candidates
        ):
            return artifact
    return None


def canonical_return_artifact_keys(
    values: Iterable[object], *, allowed_keys: Iterable[str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve explicit catalog aliases and preserve the first canonical occurrence."""
    allowed = frozenset(allowed_keys)
    resolved: list[str] = []
    unknown: list[str] = []
    for value in values:
        artifact = resolve_return_artifact(str(value))
        if artifact is None or artifact.key not in allowed:
            unknown.append(str(value))
        elif artifact.key not in resolved:
            resolved.append(artifact.key)
    return tuple(resolved), tuple(unknown)


def suggest_return_artifact(text: object, *, allowed_keys: Iterable[str]) -> str:
    """Return one conservative canonical suggestion, or an empty string when ambiguous."""
    allowed = frozenset(allowed_keys)
    candidates: dict[str, str] = {}
    for artifact in RETURN_ARTIFACTS:
        if artifact.key not in allowed:
            continue
        for value in (artifact.key, *artifact.aliases):
            candidates[normalize_return_artifact_text(value)] = artifact.key
    matches = get_close_matches(normalize_return_artifact_text(text), tuple(candidates), n=3, cutoff=0.8)
    keys = {candidates[match] for match in matches}
    return next(iter(keys)) if len(keys) == 1 else ""
