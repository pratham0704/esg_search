"""
Central configuration for the ESG search pipeline.

Every tunable value in this system (endpoints, timeouts, chunk sizes,
similarity thresholds) lives here, validated at startup, not scattered
as magic numbers across modules. If a required setting is missing or
malformed, the application fails immediately on boot, not three stages
deep into a pipeline run at 2am.
"""

from __future__ import annotations

from functools import lru_cache
from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class CellarSettings(BaseSettings):
    """Settings for talking to the EU Publications Office Cellar repository."""

    model_config = SettingsConfigDict(env_prefix="CELLAR_")

    sparql_endpoint: HttpUrl = Field(
        default="https://publications.europa.eu/webapi/rdf/sparql",
        description="Public Cellar SPARQL endpoint. No authentication required.",
    )
    rest_base_url: HttpUrl = Field(
        default="https://publications.europa.eu/resource/cellar",
        description="Base URL for fetching document content via Cellar's REST interface.",
    )
    query_timeout_seconds: int = Field(
        default=45,
        description=(
            "Client-side timeout for SPARQL queries. The endpoint itself "
            "enforces a 60s server-side timeout; we time out slightly "
            "earlier so we can distinguish 'server killed it' from "
            "'we gave up first' in logs."
        ),
    )
    max_concurrent_requests: int = Field(
        default=3,
        description=(
            "Cellar throttles by IP. Documented safe ceiling is 5 "
            "concurrent connections; we stay under that with margin "
            "rather than push the exact limit."
        ),
    )
    request_language: str = Field(
        default="ENG",
        description=(
            "ISO-ish language code used in Cellar's authority table URIs. "
            "Every query MUST filter on this, or Cellar returns every "
            "language expression of a document, up to 24x the expected rows."
        ),
    )
    user_agent: str = Field(
        default="esg-search-pipeline/0.1 (learning project)",
        description="Cellar's own docs ask for a descriptive User-Agent header.",
    )


class PipelineSettings(BaseSettings):
    """Settings for the chunking, indexing, and search stages."""

    model_config = SettingsConfigDict(env_prefix="PIPELINE_")

    chunk_target_tokens: int = Field(
        default=400,
        description=(
            "Target chunk size in tokens. Legal text has dense, precise "
            "language, so this is deliberately smaller than the 1000-2000 "
            "token range often used for general prose, to keep each chunk "
            "focused on a small number of related provisions."
        ),
    )
    chunk_overlap_tokens: int = Field(
        default=60,
        description=(
            "Token overlap between adjacent chunks, so a provision that "
            "spans a chunk boundary isn't split with no shared context "
            "on either side."
        ),
    )
    # embedding_model: str = Field(
    #     default="text-embedding-3-large",
    #     description="Embedding model used for the vector index.",
    # )
    # embedding_dimensions: int = Field(
    #     default=1536,
    #     description=(
    #         "Must match the actual output dimensionality of embedding_model. "
    #         "Mismatches here fail loudly at index-write time, not silently."
    #     ),
    # )
    embedding_model: str = Field(
        default="gemini-embedding-001",
        description="Embedding model used for the vector index.",
    )
    embedding_dimensions: int = Field(
        default=3072,
        description=(
            "Native output size for gemini-embedding-001. Not artificially "
            "shrunk via Matryoshka truncation, since storage cost only "
            "matters at a scale we're nowhere near yet."
        ),
    )

    semantic_weight: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description="Weight given to semantic (vector) scores in hybrid ranking.",
    )
    keyword_weight: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        description="Weight given to keyword (BM25) scores in hybrid ranking.",
    )


class Settings(BaseSettings):
    """Top-level settings, composed from the sub-settings above."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = Field(default="development")
    data_dir: str = Field(default="./data")
    # openai_api_key: str = Field(description="OpenAI API key, loaded from .env")
    gemini_api_key: str = Field(description="Gemini API key, loaded from .env")

    cellar: CellarSettings = Field(default_factory=CellarSettings)
    pipeline: PipelineSettings = Field(default_factory=PipelineSettings)


@lru_cache
def get_settings() -> Settings:
    """
    Cached settings accessor. Import and call this everywhere instead of
    constructing Settings() directly, so the whole process shares one
    validated configuration object instead of re-parsing env vars per call.
    """
    return Settings()