from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, HTTPException

from src.job.models import GenerationJob, LLMCall
from src.job.schemas import JobRead, LLMCallRead, UsageGroup, UsageSummary
from src.llm.usage import summarize

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

_CALL_FIELDS = (
    "job_id",
    "purpose",
    "model",
    "attempt",
    "prompt_tokens",
    "cached_prompt_tokens",
    "completion_tokens",
    "reasoning_tokens",
    "total_tokens",
    "latency_ms",
)


# Declared before `/{job_id}` so "usage" is not parsed as a job id.
@router.get("/usage", response_model=list[UsageGroup])
async def usage_by_job_type_and_model() -> list[UsageGroup]:
    """Token and latency totals across every recorded call, per job type and model.

    The baseline for token optimisation: what a plan or a simulation costs today,
    and how much of it is retries.
    """
    rows = await LLMCall.all().values(*_CALL_FIELDS, job_type="job__job_type")
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["job_type"], row["model"])].append(row)
    return [
        UsageGroup(
            job_type=job_type,
            model=model,
            jobs=len({row["job_id"] for row in group}),
            usage=UsageSummary(**summarize(group)),
        )
        for (job_type, model), group in sorted(groups.items())
    ]


@router.get("/{job_id}", response_model=JobRead)
async def get_job(job_id: UUID) -> JobRead:
    """What the frontend polls until the status is terminal.

    Reads Postgres, not Celery's result backend — the UI never depends on
    Celery internals.
    """
    job = await GenerationJob.get_or_none(id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    rows = await LLMCall.filter(job_id=job_id).values(*_CALL_FIELDS)
    return JobRead(
        id=job.id,
        job_type=job.job_type,
        status=job.status,
        artifact_id=job.artifact_id,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        usage=UsageSummary(**summarize(rows)) if rows else None,
    )


@router.get("/{job_id}/calls", response_model=list[LLMCallRead])
async def get_job_calls(job_id: UUID) -> list[LLMCall]:
    """Every model call the job made, attempts and retries in order."""
    if not await GenerationJob.exists(id=job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    return await LLMCall.filter(job_id=job_id).order_by("created_at")
