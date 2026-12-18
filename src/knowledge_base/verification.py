"""Resolve hashed file citations using the verified ingestion identity map."""

from .query import query_store


def resolve_citations(citations, report: dict) -> list[dict]:
    resolved = []
    for citation in citations:
        matches = [item for item in report["files"] if item["status"] == "ACTIVE" and citation.file_name in {
            item["display_name"], item.get("document_name", ""), item.get("document_name", "").rsplit("/", 1)[-1],
        } and citation.file_name]
        item = matches[0] if len(matches) == 1 else None
        resolved.append({
            "file_name": citation.file_name, "source": citation.source,
            "article_id": item["id"] if item else None,
            "article_url": item["article_url"] if item else None,
            "resolution": "ingestion_identity_map" if item else "unresolved",
            "source_contains_article_url": bool(item and item["article_url"] in citation.source),
        })
    return resolved


def verify_query(client, report: dict, question: str, expected_article_id: int) -> dict:
    result = query_store(client, report["store_name"], question)
    citations = resolve_citations(result.citations, report)
    return {"question": question, "answer": result.answer, "citations": citations,
            "expected_article_id": expected_article_id,
            "expected_article_cited": any(item["article_id"] == expected_article_id for item in citations),
            "note": "Identity check only; answer correctness must also be reviewed against the source article."}
