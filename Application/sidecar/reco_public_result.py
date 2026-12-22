"""Common public job projection over the canonical reconciliation contracts."""
from Application.business_records.public_projection import public_business_value
from Application.processing.reco.common.public_result import public_reco_result
from Application.sidecar.models import RecoJobStatusResponse


def public_reco_job(payload: dict, outputs: list[dict]) -> dict:
    canonical = RecoJobStatusResponse.model_validate(payload)
    public = public_business_value(canonical.model_dump(mode="json", exclude={"data"}))
    public["outputs"] = list(outputs)
    public["data"] = public_reco_result(canonical.data, outputs) if canonical.data else None
    return public
