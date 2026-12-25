"""Model-to-schema serialisation shared by the job endpoints."""

from __future__ import annotations

from typing import Any

from app.db.models import Asset, Job
from app.schemas.jobs import JobError, JobResponse, JobResult
from app.schemas.uploads import AssetSummary


def asset_summary(asset: Asset) -> AssetSummary:
    return AssetSummary(
        id=asset.id,
        role="output" if asset.role == "output" else "input",
        original_filename=asset.original_filename,
        detected_mime=asset.detected_mime,
        size_bytes=asset.size_bytes,
        sha256=asset.sha256,
        probe=asset.probe_json,
        created_at=asset.created_at,
        expires_at=asset.expires_at,
    )


def asset_summary_or_none(asset: Asset | None) -> AssetSummary | None:
    return asset_summary(asset) if asset is not None else None


def job_response(
    job: Job,
    *,
    input_asset: Asset | None,
    output_asset: Asset | None,
    warnings: list[str] | None = None,
) -> JobResponse:
    plan = job.plan or {}
    raw_warnings = plan.get("warnings")
    plan_warnings: list[Any] = raw_warnings if isinstance(raw_warnings, list) else []
    losslessness = plan.get("losslessness") if isinstance(plan.get("losslessness"), str) else None

    result: JobResult | None = None
    if job.status == "succeeded" and output_asset is not None:
        source_size = input_asset.size_bytes if input_asset else 0
        delta = (
            round((output_asset.size_bytes - source_size) / source_size * 100, 1)
            if source_size
            else None
        )
        result = JobResult(
            size_delta_pct=delta,
            losslessness_achieved=losslessness,
            warnings=[str(item) for item in plan_warnings],
        )

    error = (
        JobError(code=job.error_code, message=job.error_message or "The job failed.")
        if job.error_code
        else None
    )

    return JobResponse(
        id=job.id,
        kind=job.kind,
        category=job.category,
        status=job.status,
        progress=job.progress,
        target_format=job.target_format,
        preset=job.preset,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        expires_at=job.expires_at,
        error=error,
        plan=job.plan,
        input=asset_summary_or_none(input_asset),
        output=asset_summary_or_none(output_asset),
        result=result,
        warnings=warnings or [],
    )
