"""Metadata and readable-content validation, preserving original HTML bytes."""

from dataclasses import asdict

import pytest

from src.scraper import InvalidResponseError
from src.scraper.models import Article, ArticleReference


def test_article_preserves_html_code_and_relative_links(api_article):
    payload = api_article(42)

    article = Article.from_api(payload)

    assert asdict(article) == {
        "id": 42, "title": payload["title"], "url": payload["html_url"],
        "updated_at": payload["updated_at"], "html_content": payload["body"],
    }
    assert '<a href="../related">' in article.html_content
    assert "<pre><code>echo example</code></pre>" in article.html_content
    assert "connect the player to your account" in article.visible_text


@pytest.mark.parametrize("field,value", [
    ("id", True), ("id", 0), ("id", "42"), ("title", " "), ("title", None),
    ("html_url", "https://example.com/hc/en-us/articles/42"),
    ("html_url", "https://support.optisigns.com/hc/en-us/articles/999"),
    ("html_url", "http://support.optisigns.com/hc/en-us/articles/42"),
    ("html_url", None), ("updated_at", None), ("updated_at", "yesterday"),
    ("html_url", "https://[invalid"),
    ("updated_at", "2026-12-17"), ("draft", True),
])
def test_invalid_article_metadata_is_rejected(api_article, field, value):
    payload = api_article(42)
    payload[field] = value

    with pytest.raises(InvalidResponseError):
        ArticleReference.from_api(payload)


@pytest.mark.parametrize("body", [None, "", "  ", "<p> </p>", "<script>not article text</script><style>hidden</style>"])
def test_empty_or_non_readable_body_is_rejected(api_article, body):
    payload = api_article()
    payload["body"] = body

    with pytest.raises(InvalidResponseError):
        Article.from_api(payload)


def test_validation_preview_excludes_scripts_and_decodes_entities(api_article):
    payload = api_article()
    payload["body"] = "<h2>Setup &amp; usage</h2><script>secret script text</script><p>Connect player.</p>"

    article = Article.from_api(payload)

    assert article.visible_text == "Setup & usage Connect player."
    assert article.html_content == payload["body"]


@pytest.mark.parametrize("payload", [None, [], "login page"])
def test_non_object_article_is_rejected(payload):
    with pytest.raises(InvalidResponseError, match="JSON object"):
        Article.from_api(payload)
