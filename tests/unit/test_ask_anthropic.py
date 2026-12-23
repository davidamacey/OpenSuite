"""Claude as the answering model: the request, the stream, its failures and the provider switch."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from test_fusion import settings

from opensuite.portal.ask import LlmRefusedError, LlmUnavailableError, Message
from opensuite.portal.ask.anthropic_llm import AnthropicLlm
from opensuite.portal.ask.llm import OpenAiLlm
from opensuite.portal.routes import build_llm

MESSAGES = [Message("system", "rules"), Message("user", "question")]
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def started() -> SimpleNamespace:
    return SimpleNamespace(type="content_block_start")


def delta(**parts: str) -> SimpleNamespace:
    return SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(**parts))


def text(piece: str) -> SimpleNamespace:
    return delta(type="text_delta", text=piece)


def status_error(kind: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    return kind("no", response=httpx2.Response(status, request=REQUEST), body=None)


class FakeStream:
    """What ``messages.stream`` returns: a context manager that is also the events."""

    def __init__(
        self,
        *events: SimpleNamespace,
        stop_reason: str = "end_turn",
        error: Exception | None = None,
        late_error: Exception | None = None,
        pause_s: float = 0,
    ) -> None:
        self.events = events
        self.stop_reason = stop_reason
        self.error = error
        self.late_error = late_error
        self.pause_s = pause_s
        self.closed = False

    async def __aenter__(self) -> FakeStream:
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.closed = True

    async def __aiter__(self) -> AsyncIterator[SimpleNamespace]:
        for event in self.events:
            yield event
            await asyncio.sleep(self.pause_s)
        if self.late_error:
            raise self.late_error

    async def get_final_message(self) -> SimpleNamespace:
        return SimpleNamespace(stop_reason=self.stop_reason)


class FakeSdk:
    """Stands in for ``anthropic.AsyncAnthropic``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, stream: FakeStream) -> None:
        self.built: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []
        self.answer = stream
        monkeypatch.setattr(anthropic, "AsyncAnthropic", self)

    def __call__(self, **options: Any) -> SimpleNamespace:
        self.built.append(options)
        return SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **request: Any) -> FakeStream:
        self.requests.append(request)
        return self.answer


def claude(**values: object) -> AnthropicLlm:
    return AnthropicLlm(settings(llm_api_key="key-value", **values))


async def answer_of(llm: AnthropicLlm) -> list[str]:
    async with asyncio.timeout(5):
        return [piece async for piece in llm.stream(MESSAGES)]


async def test_only_the_text_is_passed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = FakeStream(
        started(), delta(type="thinking_delta", thinking="hmm"), text("Ann "), text("[1].")
    )
    FakeSdk(monkeypatch, stream)

    assert await answer_of(claude()) == ["Ann ", "[1]."]
    assert stream.closed


async def test_the_request_has_the_rules_apart_and_no_sampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = FakeSdk(monkeypatch, FakeStream(text("ok")))

    await answer_of(claude(llm_reasoning_effort="high", llm_timeout_s=90))

    assert sdk.requests == [
        {
            "model": "claude-haiku-5-5",
            "max_tokens": 16000,
            "system": "rules",
            "messages": [{"role": "user", "content": "question"}],
            "output_config": {"effort": "high"},
        }
    ]
    assert sdk.built == [
        {"api_key": "key-value", "timeout": anthropic.Timeout(90, connect=3), "max_retries": 2}
    ]


async def test_a_refusal_is_told_apart_from_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSdk(monkeypatch, FakeStream(text("No"), stop_reason="refusal"))

    with pytest.raises(LlmRefusedError):
        await answer_of(claude())


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (status_error(anthropic.AuthenticationError, 401), "key refused"),
        (status_error(anthropic.PermissionDeniedError, 403), "key refused"),
        (status_error(anthropic.RateLimitError, 429), "rate limited"),
        (status_error(anthropic.NotFoundError, 404), "status 404"),
        (status_error(anthropic.InternalServerError, 529), "status 529"),
        (anthropic.APIConnectionError(request=REQUEST), "APIConnectionError"),
        (anthropic.APITimeoutError(request=REQUEST), "APITimeoutError"),
    ],
)
async def test_an_error_of_the_api_means_unavailable(
    monkeypatch: pytest.MonkeyPatch, error: Exception, reason: str
) -> None:
    FakeSdk(monkeypatch, FakeStream(error=error))

    with pytest.raises(LlmUnavailableError, match=reason):
        await answer_of(claude())


async def test_an_error_in_the_middle_of_the_stream_means_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broken = anthropic.APIConnectionError(request=REQUEST)
    FakeSdk(monkeypatch, FakeStream(text("Ann "), late_error=broken))

    with pytest.raises(LlmUnavailableError):
        await answer_of(claude())


@pytest.mark.parametrize(
    ("events", "limits"),
    [
        ([SimpleNamespace(type="message_start")] * 2, {"llm_first_token_timeout_s": 0.05}),
        ([text("a"), text("b")], {"llm_timeout_s": 0.1}),
    ],
)
async def test_a_slow_model_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, events: list[SimpleNamespace], limits: dict[str, float]
) -> None:
    stream = FakeStream(*events, pause_s=2)
    FakeSdk(monkeypatch, stream)

    with pytest.raises(LlmUnavailableError):
        await answer_of(claude(**limits))

    assert stream.closed


async def test_thinking_counts_as_started(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSdk(monkeypatch, FakeStream(started(), text("late"), pause_s=0.2))

    assert await answer_of(claude(llm_first_token_timeout_s=0.05)) == ["late"]


async def test_without_a_key_it_is_unavailable_and_nothing_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = FakeSdk(monkeypatch, FakeStream(text("never")))
    llm = AnthropicLlm(settings())

    assert await llm.available() is False
    with pytest.raises(LlmUnavailableError):
        await answer_of(llm)
    await llm.aclose()
    assert sdk.built == []


async def test_with_a_key_it_is_available() -> None:
    llm = claude()

    assert await llm.available() is True
    await llm.aclose()


@pytest.mark.parametrize(
    ("values", "kind", "model"),
    [
        ({}, AnthropicLlm, "claude-haiku-5-5"),
        ({"llm_provider": "openai"}, OpenAiLlm, "muse-glimmer-gptq"),
        ({"llm_provider": "openai", "llm_model": "other"}, OpenAiLlm, "other"),
        ({"llm_model": "claude-sonnet-5-6"}, AnthropicLlm, "claude-sonnet-5-6"),
    ],
)
async def test_the_provider_picks_the_client_and_its_model(
    values: dict[str, str], kind: type, model: str
) -> None:
    config = settings(**values)
    llm = build_llm(config)

    assert type(llm) is kind
    assert config.llm_model == model
    await llm.aclose()
