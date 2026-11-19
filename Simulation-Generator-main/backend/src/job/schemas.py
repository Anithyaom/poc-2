from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class JobAccepted(BaseModel):
    """The 202 body every generation endpoint returns."""

    job_id: UUID


class UsageSummary(BaseModel):
    """Totals over a set of LLM calls. Token sums count only calls that reported them."""

    calls: int
    retries: int
    prompt_tokens: int
    cached_prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    total_tokens: int
    latency_ms: int
    models: list[str]


class JobRead(BaseModel):
    id: UUID
    job_type: str
    status: str
    artifact_id: UUID | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    # Null while the job is queued or running: calls are written when it finishes.
    usage: UsageSummary | None = None


class LLMCallRead(BaseModel):
    id: UUID
    purpose: str
    provider: str
    model: str
    attempt: int
    outcome: str
    finish_reason: str | None
    prompt_tokens: int | None
    cached_prompt_tokens: int | None
    completion_tokens: int | None
    reasoning_tokens: int | None
    total_tokens: int | None
    latency_ms: int
    created_at: datetime


class UsageGroup(BaseModel):
    job_type: str
    model: str
    jobs: int
    usage: UsageSummary
