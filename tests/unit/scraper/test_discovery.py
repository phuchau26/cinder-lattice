"""Cursor/offset traversal, duplicate filtering, limits and malformed pages."""

import pytest

from src.scraper import HelpCenterError, InvalidResponseError
from src.scraper.client import BASE_URL
from src.scraper.discovery import discover_articles

NEXT = BASE_URL + "/api/v2/help_center/en-us/articles?page%5Bafter%5D=next-cursor"


def cursor_page(rows, next_url=None):
    return {"articles": rows, "meta": {"has_more": next_url is not None}, "links": {"next": next_url}}


def test_cursor_pagination_and_duplicates_across_pages(http_client, http_session, http_response, api_article):
    pages = [cursor_page([api_article(1), api_article(2)], NEXT), cursor_page([api_article(2), api_article(3)])]
    http_session.get.side_effect = [http_response(page) for page in pages]
    captured = []

    result = discover_articles(http_client, limit=10, page_size=2, on_page=lambda number, data: captured.append((number, data)))

    assert [article.id for article in result.articles] == [1, 2, 3]
    assert result.pages_fetched == 2
    assert result.duplicates_skipped == 1
    assert result.more_available is False
    assert captured == [(1, pages[0]), (2, pages[1])]
    first, second = http_session.get.call_args_list
    assert first.kwargs["params"] == {"page[size]": 2, "sort_by": "updated_at", "sort_order": "desc"}
    assert second.args[0] == NEXT
    assert second.kwargs["params"] is None


def test_offset_pagination_is_supported(http_client, http_session, http_response, api_article):
    next_page = "/api/v2/help_center/en-us/articles.json?page=2"
    http_session.get.side_effect = [
        http_response({"articles": [api_article(1)], "next_page": next_page}),
        http_response({"articles": [api_article(2)], "next_page": None}),
    ]

    result = discover_articles(http_client, limit=10)

    assert [article.id for article in result.articles] == [1, 2]
    assert http_session.get.call_args_list[1].args[0] == BASE_URL + next_page


def test_limit_stops_before_requesting_more_pages(http_client, http_session, http_response, api_article):
    http_session.get.return_value = http_response(cursor_page([api_article(1), api_article(2)], NEXT))

    result = discover_articles(http_client, limit=1)

    assert [article.id for article in result.articles] == [1]
    assert result.more_available is True
    assert http_session.get.call_count == 1


def test_empty_last_page_is_a_valid_end(http_client, http_session, http_response):
    http_session.get.return_value = http_response(cursor_page([]))

    result = discover_articles(http_client)

    assert result.articles == []
    assert result.pages_fetched == 1
    assert result.more_available is False


def test_pagination_loop_is_detected(http_client, http_session, http_response, api_article):
    http_session.get.return_value = http_response(cursor_page([api_article(1)], NEXT))

    with pytest.raises(HelpCenterError, match="loop"):
        discover_articles(http_client, limit=3)

    assert http_session.get.call_count == 2


def test_max_pages_bounds_non_repeating_pagination(http_client, http_session, http_response, api_article):
    http_session.get.return_value = http_response(cursor_page([api_article(1)], NEXT))

    with pytest.raises(HelpCenterError, match="max_pages"):
        discover_articles(http_client, limit=3, max_pages=1)

    assert http_session.get.call_count == 1


def test_external_next_page_is_not_followed(http_client, http_session, http_response, api_article):
    http_session.get.return_value = http_response(cursor_page([api_article(1)], "https://evil.example/steal"))

    with pytest.raises(HelpCenterError, match="outside"):
        discover_articles(http_client, limit=3)

    assert http_session.get.call_count == 1


@pytest.mark.parametrize("payload", [
    {"error": "login required"},
    {"articles": {}, "next_page": None},
    {"articles": []},
    {"articles": [], "meta": {"has_more": "true"}, "links": {}},
    {"articles": [], "meta": {"has_more": True}, "links": {"next": None}},
    {"articles": [], "next_page": 3},
])
def test_http_200_malformed_list_or_pagination_is_rejected(http_client, http_session, http_response, payload):
    http_session.get.return_value = http_response(payload)

    with pytest.raises(InvalidResponseError):
        discover_articles(http_client)


@pytest.mark.parametrize("kwargs", [{"limit": 0}, {"page_size": 101}, {"max_pages": 0}, {"limit": True}])
def test_invalid_discovery_limits_are_rejected(http_client, http_session, kwargs):
    with pytest.raises(ValueError):
        discover_articles(http_client, **kwargs)
    http_session.get.assert_not_called()
