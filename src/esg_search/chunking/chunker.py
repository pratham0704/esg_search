"""
Splits DocumentSections into Chunks sized for embedding.

Chunks never cross section boundaries (an article never merges with the
next article). Within a section, text is split by token count with
overlap, so content near a chunk boundary isn't stranded with zero
shared context on either side.
"""

from __future__ import annotations

import hashlib

import structlog
import tiktoken

from esg_search.config.models import Chunk, DocumentSection, NormalizedDocument
from esg_search.config.settings import get_settings

logger = structlog.get_logger(__name__)

_ENCODING = tiktoken.get_encoding("cl100k_base")


def chunk_document(document: NormalizedDocument) -> list[Chunk]:
    settings = get_settings().pipeline
    chunks: list[Chunk] = []

    for section in document.sections:
        section_chunks = _chunk_section(
            section,
            celex=document.celex,
            document_title=document.title,
            document_type=document.document_type,
            target_tokens=settings.chunk_target_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        )
        chunks.extend(section_chunks)

    logger.info("chunking_complete", celex=document.celex, chunk_count=len(chunks))
    return chunks


def _chunk_section(
    section: DocumentSection,
    celex: str,
    document_title: str,
    document_type,
    target_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    tokens = _ENCODING.encode(section.text)

    if len(tokens) <= target_tokens:
        return [_build_chunk(section, section.text, 0, celex, document_title, document_type)]

    pieces: list[Chunk] = []
    start = 0
    offset = 0
    while start < len(tokens):
        end = min(start + target_tokens, len(tokens))
        piece_tokens = tokens[start:end]
        piece_text = _ENCODING.decode(piece_tokens)

        pieces.append(
            _build_chunk(section, piece_text, offset, celex, document_title, document_type)
        )

        if end == len(tokens):
            break
        start = end - overlap_tokens
        offset += 1

    return pieces


def _build_chunk(
    section: DocumentSection,
    text: str,
    offset: int,
    celex: str,
    document_title: str,
    document_type,
) -> Chunk:
    chunk_id_source = f"{celex}:{section.identifier}:{offset}"
    chunk_id = hashlib.sha256(chunk_id_source.encode()).hexdigest()[:16]

    return Chunk(
        chunk_id=chunk_id,
        celex=celex,
        document_title=document_title,
        document_type=document_type,
        section_type=section.section_type,
        section_identifier=section.identifier,
        text=text,
        token_count=len(_ENCODING.encode(text)),
    )