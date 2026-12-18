"""Per-article retrieval checks real content fields, not just HTTP status."""

import pytest

from src.scraper import HelpCenterHTTPError, InvalidResponseError
from src.scraper.client import BASE_URL
from src.scraper.fetcher import fetch_article


def test_fetch_preserves_body_and_captures_original_payload(http_client, http_session, http_response, api_article):
    payload = {"article": api_article(42)}
    http_session.get.return_value = http_response(payload)
    captured = []

    article = fetch_article(http_client, 42, on_payload=captured.append)

    assert article.id == 42
    assert article.title == payload["article"]["title"]
    assert article.html_content == payload["article"]["body"]
    assert captured == [payload]
    assert http_session.get.call_args.args[0] == BASE_URL + "/api/v2/help_center/en-us/articles/42.json"


@pytest.mark.parametrize("status", [404, 410])
def test_deleted_article_returns_none_without_retry(http_client, http_session, http_response, status):
    http_session.get.return_value = http_response(status=status)

    assert fetch_article(http_client, 42) is None
    assert http_session.get.call_count == 1


def test_forbidden_article_is_not_misreported_as_deleted(http_client, http_session, http_response):
    http_session.get.return_value = http_response(status=403)

    with pytest.raises(HelpCenterHTTPError) as caught:
        fetch_article(http_client, 42)

    assert caught.value.status_code == 403


def test_mismatched_article_id_is_rejected(http_client, http_session, http_response, api_article):
    http_session.get.return_value = http_response({"article": api_article(99)})

    with pytest.raises(InvalidResponseError, match="requested ID"):
        fetch_article(http_client, 42)


@pytest.mark.parametrize("payload", [{"error": "not an article"}, {"article": None}, {"article": {}}])
def test_http_200_without_article_is_rejected(http_client, http_session, http_response, payload):
    http_session.get.return_value = http_response(payload)

    with pytest.raises(InvalidResponseError):
        fetch_article(http_client, 42)


def test_http_200_empty_body_is_rejected(http_client, http_session, http_response, api_article):
    payload = api_article(42)
    payload["body"] = ""
    http_session.get.return_value = http_response({"article": payload})

    with pytest.raises(InvalidResponseError, match="body"):
        fetch_article(http_client, 42)


@pytest.mark.parametrize("article_id", [0, -1, True, "42"])
def test_invalid_requested_id_is_rejected_before_network(http_client, http_session, article_id):
    with pytest.raises(ValueError):
        fetch_article(http_client, article_id)
    http_session.get.assert_not_called()
