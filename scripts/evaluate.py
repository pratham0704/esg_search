"""
Simple evaluation script: run known questions through hybrid search,
check whether the expected correct answer actually appears, and at
what rank.
"""

from google import genai
import os
from esg_search.config.settings import get_settings
from esg_search.indexing.vector_store import search_hybrid

settings = get_settings()
os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
client = genai.Client()

EVALUATION_SET = [
    {"question": "when does this law start applying", "expected_article": "Article 7"},
    {"question": "what do countries need to do to bring this into their own national law", "expected_article": "Article 5"},
    {"question": "who is this directive addressed to", "expected_article": "Article 8"},
]

for case in EVALUATION_SET:
    query_embedding = client.models.embed_content(
        model="gemini-embedding-001", contents=[case["question"]]
    ).embeddings[0].values

    results = search_hybrid(case["question"], query_embedding, limit=5)

    found_at_rank = None
    for i, r in enumerate(results, start=1):
        if r["section_identifier"] and case["expected_article"] in r["section_identifier"].replace("\xa0", " "):
            found_at_rank = i
            break
    
    status = f"FOUND at rank {found_at_rank}" if found_at_rank else "NOT FOUND in top 5"
    print(f"{case['question']!r} -> expected {case['expected_article']}: {status}")