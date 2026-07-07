# ESG Hybrid Search

Hybrid keyword + semantic search over EU sustainability regulatory documents,
built as a real, working pipeline against a genuine, unpredictable external
data source, EUR-Lex's Cellar repository, and the Corporate Sustainability
Reporting Directive (CSRD) regulatory cluster specifically.

## What this actually does

Given a plain English question, this system returns real, ranked, relevant
sections from CSRD and its related amending legislation, combining two
genuinely different search techniques:

- **Semantic search**, via Gemini embeddings and pgvector, finding results
  based on meaning, even when the question shares no exact words with the
  correct answer.
- **Keyword search**, via Postgres full-text search, finding results based
  on precise term and phrase matching.
- **Hybrid ranking**, combining both signals with configurable weights,
  so the system benefits from both approaches rather than picking one.

The pipeline was validated with a real evaluation script, checking whether
known-correct articles are actually found for real, natural-language
questions, not just eyeballing whether results "look reasonable."

## Architecture

Raw HTML (data/raw/)
↓
NORMALIZATION → extract real legal structure (articles, recitals)
↓ from EUR-Lex's HTML, respecting article
↓ boundaries rather than blind text splitting
CHUNKING → token-aware splitting with overlap, never
↓ crossing a section boundary
EMBEDDING → Gemini embeddings, batched respecting the
↓ provider's real API limits
DUAL INDEXING → pgvector for semantic search, Postgres
↓ full-text search for keyword search,
↓ one database, both jobs
HYBRID SEARCH → min-max normalized, weighted combination
↓ of both search results
EVALUATION → real questions, known-correct answers,
honest pass/fail measurement

## A real engineering decision: manual ingestion, not automated

This project originally targeted fully automated ingestion via Cellar's
SPARQL and REST APIs. That code exists in this repository
(`src/esg_search/ingestion/`) and genuinely works, verified end to end
against live EUR-Lex data.

Getting there required reverse-engineering several undocumented or
poorly-documented specifics of Cellar's data model, including:

- The correct RDF predicate for legislative relationships
  (`resource_legal_amends_resource_legal`, not the predicate implied by
  some public documentation)
- SPARQL literal matching behavior specific to this endpoint
- Cellar's four-level content model (Work → Expression → Manifestation →
  Item), where the manifestation format suffix varies per document and
  cannot be safely hardcoded

Each of these was identified and solved through direct, live testing
against the endpoint, not assumption.

**The deliberate call made here:** given the genuine time cost of
continuing to harden this against every edge case, the seven documents
used in this project's actual pipeline were downloaded directly and
manually from eur-lex.europa.eu instead. This was a conscious prioritization
of the project's actual goals, chunking strategy, embeddings,
hybrid retrieval, and evaluation, over further investment in one external
API's specific integration quirks. The automated ingestion code remains in
the repository as a working, tested reference for anyone extending this
project to a larger, automated corpus later.

## Key design decisions

**Postgres + pgvector over Pinecone.** The project's goal is genuinely
hybrid search, combining keyword and semantic retrieval. A dedicated
vector database like Pinecone excels at semantic search alone but has no
native full-text search, which would require a second, separate system
just for the keyword half, introducing sync complexity this project
avoids by using one database for both.

**Postgres full-text search over a standalone BM25 library.** Full-text
search via `tsvector` and `ts_rank_cd` keeps indexing inside the same
database as the vector index, rather than maintaining a separate,
in-memory index that doesn't scale and requires manual synchronization.

**Section-aware chunking, not blind character splitting.** CSRD is an
amending directive; its own body text frequently references article
numbers belonging to other, unrelated legislation. Chunking respects
real HTML structural markers (confirmed via direct inspection, not
assumed) rather than pattern-matching on text like "Article N", which
would have created false section boundaries throughout the document.

## Evaluation results

A small, honest evaluation set was built from facts independently
verified during development, not invented from unfamiliar material.

| Question                                                                 | Expected Article | Result        |
| ------------------------------------------------------------------------ | ---------------- | ------------- |
| "when does this law start applying"                                      | Article 7        | Found, rank 1 |
| "who is this directive addressed to"                                     | Article 8        | Found, rank 1 |
| "what do countries need to do to bring this into their own national law" | Article 5        | Found, rank 5 |

The third result is honestly weaker, likely because the question
deliberately avoids the article's own technical term ("transposition"),
making it a genuinely harder semantic match. This is treated as real,
useful signal about system behavior, not hidden or excluded.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Requires local Postgres with the pgvector extension enabled
createdb esg_search
psql esg_search -c "CREATE EXTENSION vector;"

# Add to .env:
# GEMINI_API_KEY=your-key-here
```

## Status

Core pipeline (normalization → chunking → embedding → dual indexing →
hybrid search → evaluation) is working and tested against a real,
7-document CSRD regulatory cluster. Automated ingestion exists and works
against live Cellar data but is not the current data-loading path used
by the rest of the pipeline.
