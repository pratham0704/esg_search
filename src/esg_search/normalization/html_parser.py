"""
Converts raw Cellar/EUR-Lex HTML into clean, structured NormalizedDocument
objects, extracting recitals and articles as distinct DocumentSection
entries.

Built against EUR-Lex's ELI (European Legislation Identifier) publishing
template, confirmed by direct inspection of real documents, not assumed
from general knowledge of "how legal HTML usually looks." Two class names
carry the real structural signal:

  eli-subdivision   wraps one recital in the preamble (numbered (1), (2)...)
  oj-ti-art         marks a genuine Article heading

Critically, ordinary body paragraphs (class oj-normal) frequently CONTAIN
the word "Article" followed by a number, when an amending directive like
CSRD quotes or modifies an article of some other law. Those are NOT
section boundaries. Only oj-ti-art is trusted as a real heading; text
pattern matching on "Article N" alone would be wrong here.
"""

from __future__ import annotations

import re

import structlog
from bs4 import BeautifulSoup, Tag

from esg_search.config.models import DocumentSection

logger = structlog.get_logger(__name__)

_RECITAL_NUMBER_PATTERN = re.compile(r"^\((\d+)\)$")


def extract_sections(raw_html: str) -> list[DocumentSection]:
    """
    Parse raw EUR-Lex HTML and extract recitals and articles as
    DocumentSection objects, in document order.
    """
    soup = BeautifulSoup(raw_html, "html.parser")
    sections: list[DocumentSection] = []

    sections.extend(_extract_recitals(soup))
    sections.extend(_extract_articles(soup))

    logger.info(
        "normalization_complete",
        recital_count=sum(1 for s in sections if s.section_type == "recital"),
        article_count=sum(1 for s in sections if s.section_type == "article"),
    )

    return sections


def _extract_recitals(soup: BeautifulSoup) -> list[DocumentSection]:
    """
    Each recital lives inside a div.eli-subdivision in the preamble,
    where the first oj-normal paragraph is just a bare number like "(1)"
    and subsequent oj-normal paragraphs are the actual recital text.
    """
    recitals: list[DocumentSection] = []

    for subdivision in soup.find_all("div", class_="eli-subdivision"):
        paragraphs = subdivision.find_all("p", class_="oj-normal")
        if not paragraphs:
            continue

        first_text = paragraphs[0].get_text(strip=True)
        match = _RECITAL_NUMBER_PATTERN.match(first_text)
        if not match:
            # This eli-subdivision isn't a numbered recital (could be
            # preamble boilerplate like "Having regard to..."); skip it
            # rather than guess.
            continue

        recital_number = match.group(1)
        body_text = " ".join(
            p.get_text(strip=True) for p in paragraphs[1:] if p.get_text(strip=True)
        )

        if not body_text:
            continue

        recitals.append(
            DocumentSection(
                section_type="recital",
                identifier=f"Recital {recital_number}",
                text=body_text,
            )
        )

    return recitals


def _extract_articles(soup: BeautifulSoup) -> list[DocumentSection]:
    """
    A genuine Article heading is a <p class="oj-ti-art"> tag. Everything
    between one such heading and the next (or end of document) belongs
    to that article, regardless of what that text itself contains,
    including other, unrelated "Article N" references in the body.
    """
    articles: list[DocumentSection] = []
    heading_tags = soup.find_all("p", class_="oj-ti-art")

    for i, heading in enumerate(heading_tags):
        article_identifier = heading.get_text(strip=True)
        body_parts: list[str] = []

        # Walk forward through sibling elements until we hit the next
        # article heading (or run out of siblings), collecting text.
        for sibling in heading.find_next_siblings():
            if _is_article_heading(sibling):
                break
            text = sibling.get_text(strip=True)
            if text:
                body_parts.append(text)

        body_text = " ".join(body_parts)
        if not body_text:
            logger.warning("empty_article_body", identifier=article_identifier)
            continue

        articles.append(
            DocumentSection(
                section_type="article",
                identifier=article_identifier,
                text=body_text,
            )
        )

    return articles


def _is_article_heading(tag: Tag) -> bool:
    return (
        tag.name == "p"
        and tag.get("class") is not None
        and "oj-ti-art" in tag.get("class")
    )