import asyncio

from esg_search.ingestion.cellar_client import CellarSparqlClient
from esg_search.ingestion.expression_resolver import ExpressionResolver, ExpressionNotFoundError
from esg_search.ingestion.content_fetcher import CellarContentFetcher, ContentFetchError


async def main():
    sparql_client = CellarSparqlClient()
    resolver = ExpressionResolver()
    fetcher = CellarContentFetcher()

    related_docs = await sparql_client.find_related_documents("32022L2464")
    print(f"Found {len(related_docs)} documents in the CSRD cluster\n")

    successes = []
    failures = []

    for doc_ref in related_docs:
        try:
            expression_uri = await resolver.resolve_expression_uri(doc_ref.work_uri)
            manifestation_uri = await resolver.resolve_xhtml_manifestation_uri(expression_uri)
            raw_doc = await fetcher.fetch_content(doc_ref, manifestation_uri)
            successes.append(raw_doc)
            print(f"OK    {doc_ref.celex:<18} {len(raw_doc.raw_html):>8} chars   {doc_ref.title[:50]}")
        except ExpressionNotFoundError as exc:
            failures.append((doc_ref.celex, "missing language or format", str(exc)))
            print(f"FAIL  {doc_ref.celex:<18} missing language or format: {exc}")
        except ContentFetchError as exc:
            failures.append((doc_ref.celex, "content fetch failed", str(exc)))
            print(f"FAIL  {doc_ref.celex:<18} content fetch failed: {exc}")
        except Exception as exc:
            failures.append((doc_ref.celex, "unexpected error", str(exc)))
            print(f"FAIL  {doc_ref.celex:<18} unexpected: {type(exc).__name__}: {exc}")

    print(f"\n{len(successes)} succeeded, {len(failures)} failed")


asyncio.run(main())