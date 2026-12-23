"""The embedding model on the CPU through fastembed. Implements :class:`~.Embedder`.

The weights come from the local folder that ``scripts/fetch_embed_model.sh`` fills; nothing is
downloaded here. ONNX Runtime and the tokenizer each get ``embed_threads`` threads, and one model
runs one call at a time. fastembed itself bounds the padded tokens of a model batch.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastembed import TextEmbedding

from ..settings import PortalSettings

# The commit of Qdrant/bge-small-en-v1.5-onnx-Q, the ONNX export fastembed uses for the model.
PINNED_REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
# From the model card: queries take this instruction, passages take none.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class FastEmbedder:
    """A loaded model."""

    def __init__(self, model: TextEmbedding, *, model_name: str, revision: str, batch: int) -> None:
        self._model = model
        self._batch = batch
        # One worker: concurrent calls would each add their caller's thread to ONNX Runtime's.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed")
        self.model_name = model_name
        self.revision = revision
        self.dim: int = model.embedding_size

    def _encode(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts, batch_size=self._batch)]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._worker, self._encode, list(texts))

    async def embed_query(self, text: str) -> list[float]:
        """The vector of a search, with the model's query prefix."""
        return (await self.embed_documents([QUERY_PREFIX + text]))[0]


def model_folder(settings: PortalSettings, revision: str) -> Path:
    """``<models_dir>/<model name without its organisation>/<revision>``."""
    return settings.models_dir / settings.embed_model.rsplit("/", 1)[-1] / revision


def configured_revision(settings: PortalSettings) -> str:
    """The revision the settings ask for, else the pinned one."""
    return settings.embed_revision or PINNED_REVISION


def create_embedder(settings: PortalSettings) -> FastEmbedder:
    """Load the model from the local weights; blocks, so call it off the event loop.

    Raises:
        FileNotFoundError: the weights have not been fetched.
    """
    revision = configured_revision(settings)
    folder = model_folder(settings, revision)
    if not folder.is_dir():
        raise FileNotFoundError(
            f"no embedding weights in {folder}: run scripts/fetch_embed_model.sh"
        )
    # The tokenizer's thread pool otherwise takes every core of the host.
    os.environ["RAYON_NUM_THREADS"] = str(settings.embed_threads)
    model = TextEmbedding(
        model_name=settings.embed_model,
        specific_model_path=str(folder),
        threads=settings.embed_threads,
        providers=["CPUExecutionProvider"],
        local_files_only=True,
    )
    return FastEmbedder(
        model, model_name=settings.embed_model, revision=revision, batch=settings.embed_batch
    )
