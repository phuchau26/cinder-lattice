"""Synthetic HTML and crawler JSON, entirely local and without credentials."""

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/cleaner"


@pytest.fixture
def structured_html():
    return (FIXTURES / "structured_article.html").read_text(encoding="utf-8")


@pytest.fixture
def malformed_html():
    return (FIXTURES / "malformed_article.html").read_text(encoding="utf-8")


@pytest.fixture
def record():
    def make(article_id=1, title=None, html=None):
        return {
            "id": article_id, "title": title or f"Configure Player {article_id}",
            "url": f"https://support.optisigns.com/hc/en-us/articles/{article_id}-Configure-Player",
            "updated_at": "2026-12-17T15:00:00Z",
            "html_content": html if html is not None else "<h2>Network setup</h2><p>Configure port 443 and save the player.</p>",
        }
    return make


@pytest.fixture
def dataset(tmp_path):
    def create(records, entries=None):
        source = tmp_path / "input"
        (source / "articles").mkdir(parents=True, exist_ok=True)
        for item in records:
            (source / "articles" / f"{item['id']}.json").write_text(json.dumps(item), encoding="utf-8")
        rows = entries if entries is not None else [{"id": item["id"], "title": item["title"]} for item in records]
        (source / "manifest.json").write_text(json.dumps({"fetched": len(rows), "articles": rows}), encoding="utf-8")
        return source
    return create
