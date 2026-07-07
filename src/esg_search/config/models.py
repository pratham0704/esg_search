"""
Core domain models shared across every stage of the pipeline.

Defining these up front, before any ingestion or processing code exists,
is deliberate. Every stage (ingestion, normalization, chunking, indexing)
reads and writes these same shapes, so the shapes need to be right before
the logic that populates them gets written.
"""

from __future__ import annotations

from datetime import date as Date
from enum import Enum

from pydantic import BaseModel, Field


class DocumentType(str, Enum):
    """
    Mirrors a subset of Cellar's resource-type authority table, restricted
    to the types we actually expect for the CSRD cluster. Cellar's real
    authority table has dozens of types (case law, proposals, corrigenda,
    etc); we only model the ones relevant to this slice rather than the
    full list, and extend this enum deliberately if scope grows.
    """

    DIRECTIVE = "DIR"
    DIRECTIVE_DELEGATED = "DIR_DEL"
    DIRECTIVE_IMPLEMENTING = "DIR_IMPL"
    REGULATION = "REG"
    REGULATION_DELEGATED = "REG_DEL"
    REGULATION_IMPLEMENTING = "REG_IMPL"
    DECISION = "DEC"
    UNKNOWN = "UNKNOWN"


class RawDocument(BaseModel):
    """
    Exactly what came back from Cellar, before any normalization.

    This gets persisted to data/raw/ untouched. If normalization logic
    has a bug discovered weeks from now, we replay from this rather than
    re-fetching from EUR-Lex, which may have changed in the meantime.
    """

    celex: str = Field(description="CELEX identifier, e.g. '32022L2464'")
    work_uri: str = Field(description="Cellar's canonical URI for this work")
    title: str
    document_type: DocumentType
    date_document: Date | None = None
    in_force: bool | None = None
    raw_html: str = Field(description="Unmodified HTML/XHTML manifestation as fetched")
    fetched_at: str = Field(description="ISO 8601 timestamp of when this was fetched")


class NormalizedDocument(BaseModel):
    """
    A RawDocument after boilerplate removal and structural extraction.
    Text is now clean and split into logical sections (articles, recitals),
    but not yet chunked for retrieval.
    """

    celex: str
    title: str
    document_type: DocumentType
    date_document: Date | None = None
    in_force: bool | None = None
    sections: list["DocumentSection"]


class DocumentSection(BaseModel):
    """
    A logical unit within a document: an article, a recital, an annex.
    Legal documents have real internal structure, and preserving it here
    is what lets chunking respect article boundaries instead of splitting
    blindly by character count.
    """

    section_type: str = Field(description="e.g. 'article', 'recital', 'annex'")
    identifier: str | None = Field(
        default=None, description="e.g. 'Article 12', 'Recital 4'"
    )
    text: str


class Chunk(BaseModel):
    """
    A retrievable unit: what actually gets embedded and indexed.
    Carries enough metadata to reconstruct where it came from without
    re-fetching the source document.
    """

    chunk_id: str = Field(description="Deterministic id: celex + section + offset")
    celex: str
    document_title: str
    document_type: DocumentType
    section_type: str
    section_identifier: str | None = None
    text: str
    token_count: int
    embedding: list[float] | None = Field(
        default=None,
        description="Populated by the indexing stage, not chunking itself.",
    )