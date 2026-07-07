"""
Resolves the language-specific Expression URI for a given Work.

Cellar's Work-level URI is language-agnostic; it has one Expression per
language underneath it. To actually fetch content, you need the specific
Expression URI for your target language, not the Work URI. This module
answers exactly that one question, and nothing else: given a Work, which
numbered Expression is the one in our configured language.
"""

from __future__ import annotations

import structlog
import httpx

from esg_search.config.settings import get_settings

logger = structlog.get_logger(__name__)


class ExpressionNotFoundError(Exception):
    """Raised when a Work has no Expression in the requested language."""


class ExpressionResolver:
    """Finds the correct language-specific Expression URI for a Work."""

    def __init__(self) -> None:
        self._settings = get_settings().cellar  

    async def resolve_xhtml_manifestation_uri(self, expression_uri: str) -> str:
        """
        Given an Expression URI, find which of its Manifestations is XHTML.

        Confirmed empirically that the XHTML suffix varies per document
        (.02 for some, .03 for others, depending on how many manifestation
        types exist and in what order they were catalogued). Never assume
        a fixed suffix; always resolve it.
        """
        query = f"""
        PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
        SELECT ?manifestation WHERE {{
        ?manifestation cdm:manifestation_manifests_expression <{expression_uri}> .
        ?manifestation cdm:manifestation_type "xhtml"^^<http://www.w3.org/2001/XMLSchema#string> .
        }}
        LIMIT 1
        """

        logger.info("manifestation_resolve_start", expression_uri=expression_uri)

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

        bindings = response.json()["results"]["bindings"]

        if not bindings:
            raise ExpressionNotFoundError(
                f"No XHTML manifestation found for {expression_uri}"
            )

        manifestation_uri = bindings[0]["manifestation"]["value"]
        logger.info(
            "manifestation_resolve_complete",
            expression_uri=expression_uri,
            manifestation_uri=manifestation_uri,
        )
        return manifestation_uri