"""
Stores embedded Chunks in Postgres via pgvector, and runs similarity search.
"""

from __future__ import annotations

import psycopg
import structlog

from esg_search.config.models import Chunk
from esg_search.config.settings import get_settings

logger = structlog.get_logger(__name__)

_CONNECTION_STRING = "postgresql://localhost/postgres"


def insert_chunks(chunks: list[Chunk]) -> None:
    with psycopg.connect(_CONNECTION_STRING) as conn:
        with conn.cursor() as cur:
            for chunk in chunks:
                cur.execute(
                    """
                    INSERT INTO chunks
                        (chunk_id, celex, document_title, document_type,
                         section_type, section_identifier, text, token_count, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (chunk_id) DO NOTHING
                    """,
                    (
                        chunk.chunk_id,
                        chunk.celex,
                        chunk.document_title,
                        chunk.document_type.value,
                        chunk.section_type,
                        chunk.section_identifier,
                        chunk.text,
                        chunk.token_count,
                        str(chunk.embedding),
                    ),
                )
        conn.commit()
    logger.info("chunks_inserted", count=len(chunks))


def search_similar(query_embedding: list[float], limit: int = 5) -> list[dict]:
    with psycopg.connect(_CONNECTION_STRING) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT celex, section_type, section_identifier, text,
                       embedding <=> %s::vector AS distance
                FROM chunks
                ORDER BY distance
                LIMIT %s
                """,
                (str(query_embedding), limit),
            )
            rows = cur.fetchall()

    return [
        {"celex": r[0], "section_type": r[1], "section_identifier": r[2], "text": r[3], "distance": r[4]}
        for r in rows
    ]


def search_keyword(query_text: str, limit: int = 5) -> list[dict]:
    with psycopg.connect(_CONNECTION_STRING) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT celex, section_type, section_identifier, text,
                       ts_rank_cd(text_search, plainto_tsquery('english', %s)) AS rank
                FROM chunks
                WHERE text_search @@ plainto_tsquery('english', %s)
                ORDER BY rank DESC
                LIMIT %s
                """,
                (query_text, query_text, limit),
            )
            rows = cur.fetchall()

    return [
        {"celex": r[0], "section_type": r[1], "section_identifier": r[2], "text": r[3], "rank": r[4]}
        for r in rows
    ]


def search_hybrid(query_text: str, query_embedding: list[float], limit: int = 5) -> list[dict]:
    settings = get_settings().pipeline

    semantic_results = search_similar(query_embedding, limit=20)
    keyword_results = search_keyword(query_text, limit=20)

    semantic_by_id = {(r["celex"], r["section_identifier"]): r for r in semantic_results}
    keyword_by_id = {(r["celex"], r["section_identifier"]): r for r in keyword_results}

    all_ids = set(semantic_by_id) | set(keyword_by_id)

    semantic_distances = [r["distance"] for r in semantic_results]
    keyword_ranks = [r["rank"] for r in keyword_results]

    def normalize(value, values, flip=False):
        if not values or max(values) == min(values):
            return 0.5
        normalized = (value - min(values)) / (max(values) - min(values))
        return 1 - normalized if flip else normalized

    combined = []
    for key in all_ids:
        sem = semantic_by_id.get(key)
        kw = keyword_by_id.get(key)

        sem_score = normalize(sem["distance"], semantic_distances, flip=True) if sem else 0.0
        kw_score = normalize(kw["rank"], keyword_ranks, flip=False) if kw else 0.0

        final_score = settings.semantic_weight * sem_score + settings.keyword_weight * kw_score

        source = sem or kw
        combined.append({
            "celex": source["celex"],
            "section_type": source["section_type"],
            "section_identifier": source["section_identifier"],
            "text": source["text"],
            "score": final_score,
        })

    combined.sort(key=lambda r: r["score"], reverse=True)
    return combined[:limit]