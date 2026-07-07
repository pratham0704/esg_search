"""
Fetches actual document content from Cellar, given a resolved Manifestation.

Cellar's content model is four levels deep: Work, Expression, Manifestation,
Item. This module handles the final step, fetching the actual file bytes
from a specific Manifestation, once ExpressionResolver has already
determined which Expression (language) and which Manifestation (format)
we actually want.

  Work           .../cellar/{work-id}
  Expression     .../cellar/{work-id}.{NNNN}          (one per language)
  Manifestation  .../cellar/{work-id}.{NNNN}.{NN}      (one per format)
  Item           .../cellar/{work-id}.{NNNN}.{NN}/DOC_1  (the actual file)

Confirmed empirically that the manifestation suffix mapping to XHTML is
NOT consistent across documents (.02 for some, .03 for others, depending
on how many manifestation types exist for that document). This module
therefore never guesses a suffix; it always receives an already-resolved
manifestation_uri from ExpressionResolver.resolve_xhtml_manifestation_uri.
"""

from __future__ import annotations

from datetime import datetime, timezone

import structlog
import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from esg_search.config.settings import get_settings
from esg_search.config.models import RawDocument, DocumentType
from esg_search.ingestion.cellar_client import RelatedDocumentRef

logger = structlog.get_logger(__name__)

_XHTML_ACCEPT_HEADER = "application/xhtml+xml"


class ContentFetchError(Exception):
    """Raised when document content cannot be retrieved or is empty."""


class CellarContentFetcher:
    """Fetches raw XHTML content given an already-resolved Manifestation URI."""

    def __init__(self) -> None:
        self._settings = get_settings().cellar

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.HTTPStatusError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        reraise=True,
    )
    async def fetch_content(
        self, doc_ref: RelatedDocumentRef, manifestation_uri: str
    ) -> RawDocument:
        """
        Fetch the XHTML content for a specific, already-resolved manifestation.

        manifestation_uri must point directly at a confirmed XHTML
        manifestation (see ExpressionResolver.resolve_xhtml_manifestation_uri).
        This function does not guess a suffix; that guess was the source
        of every failure in the first full-batch test run.
        """
        item_uri = f"{manifestation_uri}/DOC_1"

        logger.info("cellar_content_fetch_start", item_uri=item_uri, celex=doc_ref.celex)

        async with httpx.AsyncClient(
            timeout=self._settings.query_timeout_seconds,
            headers={
                "User-Agent": self._settings.user_agent,
                "Accept": _XHTML_ACCEPT_HEADER,
            },
        ) as client:
            response = await client.get(item_uri, follow_redirects=True)
            response.raise_for_status()

        html = response.text
        if not html or len(html) < 100:
            raise ContentFetchError(
                f"Suspiciously short or empty content for {doc_ref.celex}: "
                f"{len(html)} chars"
            )

        logger.info(
            "cellar_content_fetch_complete",
            celex=doc_ref.celex,
            content_length=len(html),
        )

        return RawDocument(
            celex=doc_ref.celex,
            work_uri=doc_ref.work_uri,
            title=doc_ref.title,
            document_type=self._map_resource_type(doc_ref.resource_type_uri),
            date_document=doc_ref.date_document or None,
            in_force=None,
            raw_html=html,
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def _map_resource_type(resource_type_uri: str) -> DocumentType:
        type_code = resource_type_uri.rsplit("/", maxsplit=1)[-1]
        try:
            return DocumentType(type_code)
        except ValueError:
            logger.warning("unknown_resource_type", uri=resource_type_uri)
            return DocumentType.UNKNOWN