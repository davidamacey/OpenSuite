"""A stand-in for a local model (provider ``openai``): the two routes Ask uses, with a cited answer.

``POST /_llm/down`` and ``POST /_llm/up`` switch it off and on, for the "model is resting" test.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

MODEL = "muse-glimmer-gptq"
# Sent first, as a reasoning model does: the portal must not forward it.
REASONING = "Reading the numbered blocks."
ANSWER = ("The archive mentions this ", "in the first moment ", "[1].")


class ChatIn(BaseModel):
    """The part of a chat request the fake looks at."""

    stream: bool = False


def _chunk(delta: dict[str, str], finish: str | None = None) -> str:
    body = {
        "id": "chatcmpl-fake",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": MODEL,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(body)}\n\n"


def _stream() -> Iterator[str]:
    yield _chunk({"role": "assistant", "reasoning_content": REASONING})
    for piece in ANSWER:
        yield _chunk({"content": piece})
    yield _chunk({}, finish="stop")
    yield "data: [DONE]\n\n"


def build_app() -> FastAPI:
    """A fake model server that starts switched on."""
    app = FastAPI()
    state = {"up": True}

    def require_up() -> None:
        if not state["up"]:
            raise HTTPException(503, "switched off")

    @app.post("/_llm/{wanted}")
    def switch(wanted: str) -> dict[str, bool]:
        if wanted not in ("up", "down"):
            raise HTTPException(404)
        state["up"] = wanted == "up"
        return {"up": state["up"]}

    @app.get("/v1/models")
    def models() -> dict[str, object]:
        require_up()
        model = {"id": MODEL, "object": "model", "created": 0, "owned_by": "fake"}
        return {"object": "list", "data": [model]}

    @app.post("/v1/chat/completions", response_model=None)
    def chat(body: ChatIn) -> StreamingResponse | dict[str, object]:
        require_up()
        if body.stream:
            return StreamingResponse(_stream(), media_type="text/event-stream")
        message = {"role": "assistant", "content": "".join(ANSWER)}
        return {
            "id": "chatcmpl-fake",
            "object": "chat.completion",
            "created": 0,
            "model": MODEL,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        }

    return app
