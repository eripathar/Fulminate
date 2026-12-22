"""Private transport envelope around the shared public business result."""
from Application.processing.reco.common.public_result import (
    RecoPublicReview, public_reco_result,
)
from Application.sidecar.reco_public_result import public_reco_job


def project_rows(rows):
    return RecoPublicReview({"rows": rows}).root["rows"]


def project_result(payload: dict, outputs: list[dict]) -> dict:
    return public_reco_result(payload, outputs)


def project_job(payload: dict, outputs: list[dict]) -> dict:
    return public_reco_job(payload, outputs)
