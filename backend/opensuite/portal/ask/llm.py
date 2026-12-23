"""The language model server, through the OpenAI SDK. It is used, never started or stopped."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Sequence
from typing import cast

import httpx2
from openai import AsyncOpenAI, DefaultAsyncHttpx2Client, OpenAIError, Timeout
from openai.types.chat import ChatCompletionChunk, ChatCompletionMessageParam

from ..settings import PortalSettings
from . import LlmUnavailableError, Message

log = logging.getLogger(__name__)

ANSWER_TOKENS = 800
CONNECT_TIMEOUT_S = 3.0
PROBE_TIMEOUT_S = 2.0
PROBE_KEPT_S = 15.0
# Reasoning is not forwarded, but it shows that the model has started.
_REASONING = ("reasoning_content", "reasoning")


def _started(chunk: ChatCompletionChunk) -> bool:
    if not chunk.choices:
        return False
    delta = chunk.choices[0].delta
    extra = delta.model_extra or {}
    return bool(delta.content) or any(extra.get(name) for name in _REASONING)


class OpenAiLlm:
    """:class:`LlmClient`, one per process. No retries: a person is waiting."""

    def __init__(
        self, settings: PortalSettings, http_client: httpx2.AsyncClient | None = None
    ) -> None:
        key = settings.llm_api_key
        self._settings = settings
        self._client = AsyncOpenAI(
            base_url=str(settings.llm_url),
            api_key=key.get_secret_value() if key else "none",
            timeout=Timeout(settings.llm_timeout_s, connect=CONNECT_TIMEOUT_S),
            max_retries=0,
            # The model is on the home network: the host's proxy settings do not apply.
            http_client=http_client
            or DefaultAsyncHttpx2Client(trust_env=False, follow_redirects=False),
        )
        self._up = False
        self._checked_at: float | None = None
        self._probe = asyncio.Lock()

    async def available(self) -> bool:
        """``GET /models`` answers; the answer is kept for a short while."""
        async with self._probe:
            now = time.monotonic()
            if self._checked_at is None or now - self._checked_at >= PROBE_KEPT_S:
                try:
                    async with asyncio.timeout(PROBE_TIMEOUT_S):
                        await self._client.models.list()
                    self._up = True
                except (OpenAIError, TimeoutError) as error:
                    log.info("language model is not answering (%s)", type(error).__name__)
                    self._up = False
                self._checked_at = now
            return self._up

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        """The answer's text as it comes, within the first-token and total time limits."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.llm_timeout_s
        first = min(deadline, loop.time() + self._settings.llm_first_token_timeout_s)
        sent = [{"role": m.role, "content": m.content} for m in messages]
        try:
            # No timeout block may span a yield: each wait gets its own.
            async with asyncio.timeout_at(first):
                chunks = await self._client.chat.completions.create(
                    model=self._settings.llm_model,
                    messages=cast("list[ChatCompletionMessageParam]", sent),
                    stream=True,
                    max_completion_tokens=ANSWER_TOKENS,
                    extra_body={"reasoning_effort": self._settings.llm_reasoning_effort},
                )
            async with chunks:
                waiting = aiter(chunks)
                started = False
                while True:
                    async with asyncio.timeout_at(deadline if started else first):
                        chunk = await anext(waiting, None)
                    if chunk is None:
                        return
                    started = started or _started(chunk)
                    if chunk.choices and chunk.choices[0].delta.content:
                        yield chunk.choices[0].delta.content
        except (OpenAIError, TimeoutError, ValueError) as error:
            log.warning("language model failed (%s)", type(error).__name__)
            raise LlmUnavailableError(type(error).__name__) from None

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.close()
