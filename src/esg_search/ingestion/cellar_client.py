"""
Client for querying the Cellar SPARQL endpoint.

This module is responsible for exactly one thing: given a starting
CELEX number, find the set of related document identifiers we want
to ingest. It does not fetch document content (see fetcher.py) and
it does not do any text processing. One responsibility per module,
same discipline as everywhere else in this pipeline.
"""

from __future__ import annotations

import structlog
import httpx
from pydantic import BaseModel
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from esg_search.config.settings import get_settings

logger = structlog.get_logger(__name__)


# The query itself, parameterized by CELEX number and language.
#
# What this actually does, mapped to Cellar's FRBR-style model:
#   1. Find the Work matching our anchor CELEX (CSRD itself)
#   2. UNION with every Work related to it via work_related_to
#      (this is how amendments and implementing acts get pulled in)
#   3. For each resulting Work, walk down to its Expression in our
#      target language only (otherwise we get up to 24x the rows,
#      one per language)
#   4. Pull back the human-facing metadata: CELEX, title, date, type
_RELATED_DOCUMENTS_QUERY = """
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>

SELECT DISTINCT ?work ?celex ?title ?date ?type WHERE {{
  {{
    ?work cdm:work_has_resource-type ?type .
    FILTER(?type IN (
      <http://publications.europa.eu/resource/authority/resource-type/DIR>,
      <http://publications.europa.eu/resource/authority/resource-type/DIR_DEL>,
      <http://publications.europa.eu/resource/authority/resource-type/DIR_IMPL>,
      <http://publications.europa.eu/resource/authority/resource-type/REG>,
      <http://publications.europa.eu/resource/authority/resource-type/REG_DEL>,
      <http://publications.europa.eu/resource/authority/resource-type/REG_IMPL>
    ))
    ?work cdm:resource_legal_id_celex ?celex .
    FILTER(CONTAINS(STR(?celex), "{celex}"))
  }}
  UNION
  {{
    ?anchor cdm:resource_legal_id_celex ?anchorCelex .
    FILTER(CONTAINS(STR(?anchorCelex), "{celex}"))
    ?anchor cdm:resource_legal_amends_resource_legal ?work .
    ?work cdm:resource_legal_id_celex ?celex .
    ?work cdm:work_has_resource-type ?type .
  }}
  UNION
  {{
    ?anchor cdm:resource_legal_id_celex ?anchorCelex .
    FILTER(CONTAINS(STR(?anchorCelex), "{celex}"))
    ?work cdm:resource_legal_amends_resource_legal ?anchor .
    ?work cdm:resource_legal_id_celex ?celex .
    ?work cdm:work_has_resource-type ?type .
  }}
  ?expr cdm:expression_belongs_to_work ?work .
  ?expr cdm:expression_uses_language
    <http://publications.europa.eu/resource/authority/language/{language}> .
  ?expr cdm:expression_title ?title .
  OPTIONAL {{ ?work cdm:work_date_document ?date . }}
}}
ORDER BY ?date
LIMIT 200
"""
class CellarQueryError(Exception):
    """Raised when the SPARQL endpoint returns an error or malformed response."""


class RelatedDocumentRef(BaseModel):
    """A lightweight reference to a document found via SPARQL, before content fetch."""

    work_uri: str
    celex: str
    title: str
    date_document: str
    resource_type_uri: str


class CellarSparqlClient:
    """
    Thin client over the Cellar SPARQL endpoint.

    Deliberately synchronous-feeling API surface (async under the hood)
    because ingestion for a v1 slice this small does not need a queue
    or worker pool. That complexity gets added if and when the document
    count actually demands it, not preemptively.
    """

    def __init__(self) -> None:
        self._settings = get_settings().cellar

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.HTTPStatusError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        reraise=True,
    )
    async def find_related_documents(self, anchor_celex: str) -> list[RelatedDocumentRef]:
        """
        Given an anchor CELEX number, return every document (including
        the anchor itself) related to it via Cellar's work_related_to
        relationship, restricted to the configured language.

        Retries on timeout or HTTP error status with exponential backoff,
        since Cellar's own documentation explicitly warns that 429s and
        503s happen under normal operation and callers are expected to
        back off, not treat them as fatal on first occurrence.
        """
        query = _RELATED_DOCUMENTS_QUERY.format(
            celex=anchor_celex,
            language=self._settings.request_language,
        )

        logger.info(
            "cellar_sparql_query_start",
            anchor_celex=anchor_celex,
            language=self._settings.request_language,
        )

        async with httpx.AsyncClient(
            timeout=self._settings.query_timeout_seconds,
            headers={
                "User-Agent": self._settings.user_agent,
                "Accept": "application/sparql-results+json",
            },
        ) as client:
            response = await client.get(
                str(self._settings.sparql_endpoint),
                params={"query": query, "format": "application/sparql-results+json"},
            )
            response.raise_for_status()

        payload = response.json()

        try:
            bindings = payload["results"]["bindings"]
        except KeyError as exc:
            raise CellarQueryError(
                f"Malformed SPARQL response, missing expected keys: {exc}"
            ) from exc

        refs = [self._binding_to_ref(b) for b in bindings]

        logger.info(
            "cellar_sparql_query_complete",
            anchor_celex=anchor_celex,
            documents_found=len(refs),
        )

        return refs

    @staticmethod
    def _binding_to_ref(binding: dict) -> RelatedDocumentRef:
        return RelatedDocumentRef(
            work_uri=binding["work"]["value"],
            celex=binding["celex"]["value"],
            title=binding["title"]["value"],
            date_document=binding.get("date", {}).get("value", ""),
            resource_type_uri=binding["type"]["value"],
        )