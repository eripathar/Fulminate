"""Common public consolidation result; native diagnostics remain on desktop."""
from Application.business_records.public_projection import public_business_value


def public_conso_result(result: dict, outputs: list[dict]) -> dict:
    public = public_business_value(result)
    public["outputs"] = outputs
    return public


def public_conso_status(job_id: str, job: dict) -> dict:
    from Application.sidecar.conso_jobs import build_job_response
    public = public_business_value(build_job_response(job_id, job).model_dump(mode="json"))
    public["outputs"] = job.get("remote_outputs", [])
    if public.get("result") is not None:
        public["result"] = public_conso_result(job["result"], public["outputs"])
    return public
