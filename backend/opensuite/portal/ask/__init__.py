"""Questions: the best moments go to the language model, which answers with citations.

``anthropic_llm`` and ``llm`` (OpenAI-compatible) implement :class:`LlmClient`, ``service``
implements :class:`AskService`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from ..schemas import AskEvent, AskIn


class LlmUnavailableError(Exception):
    """The model is off, or did not answer in time."""


class LlmRefusedError(Exception):
    """The model declined to answer this question."""


@dataclass(frozen=True)
class Message:
    """One chat message."""

    role: Literal["system", "user"]
    content: str


class LlmClient(Protocol):
    """The answering model. It is used, never started or stopped."""

    async def available(self) -> bool:
        """A cheap, cached check."""
        ...

    def stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        """The answer's text as it comes (an async generator).

        Raises:
            LlmUnavailableError: it cannot be reached or is too slow.
            LlmRefusedError: it declined, possibly after some text.
        """
        ...


class AskService(Protocol):
    """Answers one question."""

    def slot(self) -> AbstractAsyncContextManager[None]:
        """Hold one of the few places, or raise ``PortalError`` 429 ``busy``."""
        ...

    def answer(self, question: AskIn, *, host: str) -> AsyncIterator[AskEvent]:
        """Citations first, then deltas, then done or failed (an async generator)."""
        ...
