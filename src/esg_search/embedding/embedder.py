"""
Generates embeddings for a batch of Chunks using Google's Gemini API.

Gemini's embed_content endpoint enforces a hard limit of 100 items per
batch request (confirmed via a live 400 error, not assumed from docs).
Chunks are therefore split into batches of at most 100 before sending,
looping until every chunk has been embedded.
"""

from __future__ import annotations

import os

import structlog
from google import genai

from esg_search.config.models import Chunk
from esg_search.config.settings import get_settings

logger = structlog.get_logger(__name__)

_MAX_BATCH_SIZE = 100


def embed_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """
    Given a list of Chunks with embedding=None, return a new list of
    the same Chunks with embedding populated. Handles Gemini's 100-item
    batch limit by splitting into multiple requests as needed.
    """
    settings = get_settings()
    os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)

    client = genai.Client()

    logger.info(
        "embedding_start",
        chunk_count=len(chunks),
        model=settings.pipeline.embedding_model,
    )

    embedded_chunks: list[Chunk] = []

    for batch_start in range(0, len(chunks), _MAX_BATCH_SIZE):
        batch = chunks[batch_start : batch_start + _MAX_BATCH_SIZE]
        batch_texts = [chunk.text for chunk in batch]

        logger.info(
            "embedding_batch_start",
            batch_start=batch_start,
            batch_size=len(batch),
        )

        result = client.models.embed_content(
            model=settings.pipeline.embedding_model,
            contents=batch_texts,
        )

        for chunk, embedding in zip(batch, result.embeddings):
            embedded_chunks.append(chunk.model_copy(update={"embedding": embedding.values}))

    logger.info("embedding_complete", chunk_count=len(embedded_chunks))

    return embedded_chunks