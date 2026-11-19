from enum import StrEnum

from tortoise import fields
from tortoise.models import Model


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobType(StrEnum):
    GENERATE_PLAN = "generate_plan"
    REVISE_PLAN = "revise_plan"
    GENERATE_SIMULATION = "generate_simulation"
    EDIT_SIMULATION = "edit_simulation"
    # No SPIKE_SIMULATION: nothing dispatches it any more. `job_type` is a plain
    # CharField, so the milestone-0 rows keep their own string and still read back.


class GenerationJob(Model):
    """Domain-level status of a background generation.

    This — not Celery's result backend — is what the frontend polls. Redis holds
    task-level state the UI never reads.
    """

    id = fields.UUIDField(primary_key=True)
    job_type = fields.CharField(max_length=64)
    status = fields.CharField(max_length=32, default=JobStatus.QUEUED)

    # Nullable: milestone-0 spike jobs had no lab. Every job type that remains sets
    # it, but the historical rows do not, so the column stays permissive.
    lab_id = fields.UUIDField(null=True)
    # What the job acts on (e.g. the plan component / simulation being edited).
    target_id = fields.UUIDField(null=True)
    # What the job produced, once it succeeds.
    artifact_id = fields.UUIDField(null=True)

    celery_task_id = fields.CharField(max_length=255, null=True)
    error = fields.TextField(null=True)

    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "generation_jobs"

    def __str__(self) -> str:
        return f"{self.job_type}:{self.id} [{self.status}]"


class LLMCall(Model):
    """One billed model call made on behalf of a job — append-only.

    A job can make several: the first attempt, the one retry, and (in a later
    comparison run) one per model. Failed calls are rows too, because they cost
    tokens. Token columns are nullable: Ollama does not report cached or
    reasoning tokens, and a call that errored before a response has none at all.
    """

    id = fields.UUIDField(primary_key=True)
    job = fields.ForeignKeyField(
        "models.GenerationJob", related_name="llm_calls", on_delete=fields.CASCADE
    )
    # The structured-output schema name: "plan", "simulation_core", ...
    purpose = fields.CharField(max_length=64)
    provider = fields.CharField(max_length=32)
    model = fields.CharField(max_length=128)
    attempt = fields.IntField()
    outcome = fields.CharField(max_length=32)
    finish_reason = fields.CharField(max_length=32, null=True)

    prompt_tokens = fields.IntField(null=True)
    cached_prompt_tokens = fields.IntField(null=True)
    completion_tokens = fields.IntField(null=True)
    reasoning_tokens = fields.IntField(null=True)
    total_tokens = fields.IntField(null=True)
    latency_ms = fields.IntField()

    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "llm_calls"
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.purpose}#{self.attempt} {self.model} [{self.outcome}]"
