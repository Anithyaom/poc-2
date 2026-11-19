"""Usage accounting: token extraction, per-call recording, totals.

The client test swaps in a fake OpenAI client, so nothing touches the network.
"""

from types import SimpleNamespace as NS

import pytest
from pydantic import BaseModel

from src.llm import client as llm_client
from src.llm.client import LLMOutputError, structured_completion
from src.llm.usage import CallOutcome, UsageLog, summarize, token_counts


class Out(BaseModel):
    answer: str


def _response(content, *, finish="stop", usage=None, model="gpt-test-2026"):
    return NS(
        model=model,
        choices=[NS(finish_reason=finish, message=NS(content=content))],
        usage=usage,
    )


def _openai_usage(prompt=1200, cached=1024, completion=300, reasoning=120):
    return NS(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=prompt + completion,
        prompt_tokens_details=NS(cached_tokens=cached),
        completion_tokens_details=NS(reasoning_tokens=reasoning),
    )


@pytest.fixture
def fake_client(monkeypatch):
    responses: list = []

    def create(**_kwargs):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    fake = NS(chat=NS(completions=NS(create=create)))
    monkeypatch.setattr(llm_client, "get_client", lambda provider="openai": fake)
    return responses


def _call(log):
    return structured_completion(
        system="s", user="u", schema={}, schema_name="demo", model_cls=Out, usage_log=log
    )


def test_token_counts_reads_openai_details():
    assert token_counts(_openai_usage()) == {
        "prompt_tokens": 1200,
        "cached_prompt_tokens": 1024,
        "completion_tokens": 300,
        "reasoning_tokens": 120,
        "total_tokens": 1500,
    }


def test_token_counts_tolerates_ollama_and_missing_usage():
    ollama = NS(prompt_tokens=50, completion_tokens=20, total_tokens=None)
    counts = token_counts(ollama)
    assert counts["total_tokens"] == 70
    assert counts["cached_prompt_tokens"] is None
    assert counts["reasoning_tokens"] is None
    assert set(token_counts(None).values()) == {None}


def test_successful_call_is_recorded(fake_client):
    fake_client.append(_response('{"answer": "42"}', usage=_openai_usage()))
    log = UsageLog()
    out, _ = _call(log)
    assert out.answer == "42"
    [call] = log.calls
    assert call.outcome == CallOutcome.OK
    assert call.attempt == 1
    assert call.model == "gpt-test-2026"
    assert call.prompt_tokens == 1200 and call.cached_prompt_tokens == 1024
    assert call.latency_ms >= 0


@pytest.mark.parametrize(
    ("response", "outcome"),
    [
        (_response("{}", finish="length"), CallOutcome.TRUNCATED),
        (_response(""), CallOutcome.EMPTY),
        (_response("not json"), CallOutcome.INVALID_JSON),
        (_response('{"wrong": 1}'), CallOutcome.SCHEMA_ERROR),
    ],
)
def test_failed_calls_are_still_recorded(fake_client, response, outcome):
    fake_client.append(response)
    log = UsageLog()
    with pytest.raises(LLMOutputError):
        _call(log)
    assert [c.outcome for c in log.calls] == [outcome]


def test_api_error_is_recorded_and_reraised(fake_client):
    fake_client.append(ConnectionError("boom"))
    log = UsageLog()
    with pytest.raises(ConnectionError):
        _call(log)
    assert log.calls[0].outcome == CallOutcome.API_ERROR


def test_retry_is_a_second_attempt_and_rejection_is_marked(fake_client):
    fake_client.extend([_response('{"answer": "a"}'), _response('{"answer": "b"}')])
    log = UsageLog()
    _call(log)
    log.mark_last_rejected()
    _call(log)
    assert [(c.attempt, c.outcome) for c in log.calls] == [
        (1, CallOutcome.REJECTED),
        (2, CallOutcome.OK),
    ]


def test_summarize_counts_retries_and_skips_missing_tokens():
    rows = [
        {
            "model": "m1",
            "attempt": 1,
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "total_tokens": 110,
            "latency_ms": 500,
        },
        {
            "model": "m1",
            "attempt": 2,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "latency_ms": 20,
        },
    ]
    totals = summarize(rows)
    assert totals["calls"] == 2
    assert totals["retries"] == 1
    assert totals["total_tokens"] == 110
    assert totals["latency_ms"] == 520
    assert totals["models"] == ["m1"]
