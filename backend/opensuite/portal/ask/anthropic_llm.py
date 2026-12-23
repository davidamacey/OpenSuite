"""Claude, through the Anthropic SDK: the default answering model."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack

import anthropic
import httpx2
from anthropic.types import MessageParam

from ..settings import PortalSettings
from . import LlmRefusedError, LlmUnavailableError, Message

log = logging.getLogger(__name__)

# Thinking counts toward this; the prompt asks for a brief answer.
MAX_TOKENS = 16000
CONNECT_TIMEOUT_S = 3.0
# The SDK retries what is worth retrying; the first-token and total limits bound the retries too.
MAX_RETRIES = 2


def _reason(error: Exception) -> str:
    """A few words for the log; an API's message could repeat the question."""
    match error:
        case anthropic.AuthenticationError() | anthropic.PermissionDeniedError():
            return "key refused"
        case anthropic.RateLimitError():
            return "rate limited"
        case anthropic.APIStatusError():
            return f"status {error.status_code}"
        case _:
            return type(error).__name__


class AnthropicLlm:
    """:class:`LlmClient`, one per process. Without a key it is unavailable."""

    def __init__(self, settings: PortalSettings) -> None:
        key = settings.llm_api_key
        self._settings = settings
        self._client = (
            anthropic.AsyncAnthropic(
                api_key=key.get_secret_value(),
                timeout=anthropic.Timeout(settings.llm_timeout_s, connect=CONNECT_TIMEOUT_S),
                max_retries=MAX_RETRIES,
            )
            if key
            else None
        )
        if key is None:
            log.warning("Ask has no answering model: secret llm_api_key is not set")

    async def available(self) -> bool:
        """A key is set. Whether the API takes it shows with the first question."""
        return self._client is not None

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        """The answer's text as it comes, within the first-token and total time limits."""
        if self._client is None:
            raise LlmUnavailableError("no key")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.llm_timeout_s
        first = min(deadline, loop.time() + self._settings.llm_first_token_timeout_s)
        turns: list[MessageParam] = [
            {"role": m.role, "content": m.content} for m in messages if m.role != "system"
        ]
        request = self._client.messages.stream(
            model=self._settings.llm_model,
            max_tokens=MAX_TOKENS,
            system="\n\n".join(m.content for m in messages if m.role == "system"),
            messages=turns,
            output_config={"effort": self._settings.llm_reasoning_effort},
        )
        try:
            async with AsyncExitStack() as closing:
                # No timeout block may span a yield: each wait gets its own.
                async with asyncio.timeout_at(first):
                    stream = await closing.enter_async_context(request)
                events = aiter(stream)
                started = False
                while True:
                    async with asyncio.timeout_at(deadline if started else first):
                        event = await anext(events, None)
                    if event is None:
                        break
                    # A block of thinking also shows that the model has started.
                    started = started or event.type == "content_block_start"
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        started = True
                        yield event.delta.text
                final = await stream.get_final_message()
        except (anthropic.AnthropicError, httpx2.HTTPError, TimeoutError, ValueError) as error:
            reason = _reason(error)
            log.warning("language model failed (%s)", reason)
            raise LlmUnavailableError(reason) from None
        if final.stop_reason == "refusal":
            log.info("language model declined a question")
            raise LlmRefusedError

    async def aclose(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            await self._client.close()
