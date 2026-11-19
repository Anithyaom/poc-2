"""Persist a task's `UsageLog` against its job."""

import logging
import uuid

from src.job.models import LLMCall
from src.llm.usage import UsageLog

logger = logging.getLogger(__name__)


async def save_usage(job_id: uuid.UUID, log: UsageLog) -> None:
    """Write one `llm_calls` row per recorded call.

    Never raises: accounting must not turn a generated artifact into a failed job.
    """
    if not log.calls:
        return
    try:
        await LLMCall.bulk_create([LLMCall(job_id=job_id, **call.as_row()) for call in log.calls])
    except Exception:  # noqa: BLE001
        logger.exception("Could not record LLM usage for job %s", job_id)
        return
    for call in log.calls:
        logger.info(
            "LLM usage job=%s %s#%s %s %s: prompt=%s (cached %s) completion=%s in %sms",
            job_id,
            call.purpose,
            call.attempt,
            call.model,
            call.outcome,
            call.prompt_tokens,
            call.cached_prompt_tokens,
            call.completion_tokens,
            call.latency_ms,
        )
