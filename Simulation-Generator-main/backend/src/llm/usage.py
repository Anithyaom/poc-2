"""Token and latency accounting for LLM calls — pure data, no database.

`structured_completion` appends one `CallUsage` per API call to a `UsageLog` the
caller hands it. Tasks persist the log against their job once the job is done
(see `src.job.usage`), so a retry is a second row rather than a silent doubling of
cost, and a failed call is still counted: it was billed all the same.
"""

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class CallOutcome(StrEnum):
    OK = "ok"
    # Raised inside structured_completion.
    API_ERROR = "api_error"
    TRUNCATED = "truncated"
    EMPTY = "empty"
    INVALID_JSON = "invalid_json"
    SCHEMA_ERROR = "schema_error"
    # Set by the task afterwards: the response parsed, but a deterministic check
    # downstream (simulation gate, plan coherence) rejected it.
    REJECTED = "rejected"


@dataclass
class CallUsage:
    purpose: str
    provider: str
    model: str
    attempt: int
    latency_ms: int
    outcome: CallOutcome = CallOutcome.OK
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    cached_prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None

    def as_row(self) -> dict[str, Any]:
        row = asdict(self)
        row["outcome"] = str(self.outcome)
        return row


@dataclass
class UsageLog:
    calls: list[CallUsage] = field(default_factory=list)

    def next_attempt(self, purpose: str) -> int:
        return 1 + sum(1 for call in self.calls if call.purpose == purpose)

    def add(self, call: CallUsage) -> CallUsage:
        self.calls.append(call)
        return call

    def mark_last_rejected(self) -> None:
        if self.calls:
            self.calls[-1].outcome = CallOutcome.REJECTED


def _int_or_none(obj: Any, name: str) -> int | None:
    value = getattr(obj, name, None) if obj is not None else None
    return value if isinstance(value, int) else None


def token_counts(usage: Any) -> dict[str, int | None]:
    """Read token counts off an OpenAI-compatible `usage` object.

    Every field is optional: Ollama reports prompt/completion totals but no
    cached or reasoning breakdown, and some servers omit `usage` entirely.
    """
    prompt_details = getattr(usage, "prompt_tokens_details", None) if usage else None
    completion_details = getattr(usage, "completion_tokens_details", None) if usage else None
    prompt = _int_or_none(usage, "prompt_tokens")
    completion = _int_or_none(usage, "completion_tokens")
    total = _int_or_none(usage, "total_tokens")
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return {
        "prompt_tokens": prompt,
        "cached_prompt_tokens": _int_or_none(prompt_details, "cached_tokens"),
        "completion_tokens": completion,
        "reasoning_tokens": _int_or_none(completion_details, "reasoning_tokens"),
        "total_tokens": total,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals over a set of call rows (dicts with CallUsage's keys)."""

    def total(key: str) -> int:
        return sum(row.get(key) or 0 for row in rows)

    return {
        "calls": len(rows),
        "retries": sum(1 for row in rows if (row.get("attempt") or 1) > 1),
        "prompt_tokens": total("prompt_tokens"),
        "cached_prompt_tokens": total("cached_prompt_tokens"),
        "completion_tokens": total("completion_tokens"),
        "reasoning_tokens": total("reasoning_tokens"),
        "total_tokens": total("total_tokens"),
        "latency_ms": total("latency_ms"),
        "models": sorted({row["model"] for row in rows if row.get("model")}),
    }
