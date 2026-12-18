"""Bounded retries, rate limiting, and rejection of fake HTTP success pages."""

from unittest.mock import MagicMock

import pytest
import requests

from src.scraper import (
    ArticleNotFoundError, HelpCenterError, HelpCenterHTTPError,
    InvalidResponseError, RateLimitError,
)
from src.scraper.client import BASE_URL, HelpCenterClient, articles_path

ENDPOINT = "/api/v2/help_center/en-us/articles.json"


def test_success_uses_timeouts_headers_and_disables_redirects(http_client, http_session, http_response):
    response = http_response({"articles": []})
    http_session.get.return_value = response

    assert http_client.get_json(ENDPOINT, params={"page[size]": 3}) == {"articles": []}

    args = http_session.get.call_args
    assert args.args == (BASE_URL + ENDPOINT,)
    assert args.kwargs["params"] == {"page[size]": 3}
    assert args.kwargs["timeout"] == (5, 30)
    assert args.kwargs["allow_redirects"] is False
    assert args.kwargs["headers"]["Accept"] == "application/json"
    assert "Authorization" not in args.kwargs["headers"]
    response.close.assert_called_once()


@pytest.mark.parametrize("error", [requests.Timeout, requests.ConnectionError])
def test_network_failure_retries_then_succeeds(http_client, http_session, http_response, fake_clock, error):
    http_session.get.side_effect = [error("simulated"), http_response({"ok": True})]

    assert http_client.get_json(ENDPOINT) == {"ok": True}
    assert http_session.get.call_count == 2
    assert fake_clock.sleeps == [1]


def test_network_retry_count_is_bounded_and_error_is_safe(http_client, http_session, fake_clock):
    http_session.get.side_effect = requests.Timeout("sensitive transport details")

    with pytest.raises(HelpCenterError, match="exhausted") as caught:
        http_client.get_json(ENDPOINT)

    assert "sensitive" not in str(caught.value)
    assert http_session.get.call_count == 4
    assert fake_clock.sleeps == [1, 2, 4]


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_transient_server_error_retries(http_client, http_session, http_response, fake_clock, status):
    failed = http_response(status=status)
    http_session.get.side_effect = [failed, http_response()]

    assert http_client.get_json(ENDPOINT) == {"ok": True}
    assert fake_clock.sleeps == [1]
    failed.close.assert_called_once()


@pytest.mark.parametrize("header,expected", [
    ("7", 7), ("Thu, 17 Dec 2026 00:00:05 GMT", 5),
    ("invalid", 1), ("-2", 1), ("NaN", 1), ("0", 0),
])
def test_rate_limit_honors_retry_after_or_uses_backoff(http_client, http_session, http_response, fake_clock, header, expected):
    limited = http_response(status=429, headers={"Retry-After": header})
    http_session.get.side_effect = [limited, http_response()]

    assert http_client.get_json(ENDPOINT) == {"ok": True}
    assert fake_clock.sleeps == [expected]
    assert http_session.get.call_count == 2
    limited.close.assert_called_once()


def test_does_not_retry_before_long_retry_after(http_client, http_session, http_response, fake_clock):
    http_session.get.return_value = http_response(status=429, headers={"Retry-After": "120"})

    with pytest.raises(RateLimitError, match="wait budget"):
        http_client.get_json(ENDPOINT)

    assert http_session.get.call_count == 1
    assert fake_clock.sleeps == []


def test_rate_limit_exhaustion_is_explicit(http_client, http_session, http_response, fake_clock):
    http_session.get.return_value = http_response(status=429)

    with pytest.raises(RateLimitError, match="exhausted"):
        http_client.get_json(ENDPOINT)

    assert http_session.get.call_count == 4
    assert fake_clock.sleeps == [1, 2, 4]


@pytest.mark.parametrize("status", [400, 401, 403, 302, 204])
def test_permanent_http_errors_and_redirects_are_not_retried(http_client, http_session, http_response, status):
    response = http_response(status=status)
    http_session.get.return_value = response

    with pytest.raises(HelpCenterHTTPError) as caught:
        http_client.get_json(ENDPOINT)

    assert caught.value.status_code == status
    assert http_session.get.call_count == 1
    response.close.assert_called_once()


@pytest.mark.parametrize("status", [404, 410])
def test_not_found_is_distinct_and_not_retried(http_client, http_session, http_response, status):
    http_session.get.return_value = http_response(status=status)

    with pytest.raises(ArticleNotFoundError) as caught:
        http_client.get_json(ENDPOINT)

    assert caught.value.status_code == status
    assert http_session.get.call_count == 1


def test_http_200_html_challenge_is_not_success(http_client, http_session, http_response):
    response = http_response(headers={"Content-Type": "text/html"})
    http_session.get.return_value = response

    with pytest.raises(InvalidResponseError, match="non-JSON"):
        http_client.get_json(ENDPOINT)

    response.json.assert_not_called()
    response.close.assert_called_once()


def test_invalid_json_and_array_payload_are_rejected(http_client, http_session, http_response):
    response = http_response()
    response.json.side_effect = ValueError("invalid JSON")
    http_session.get.return_value = response
    with pytest.raises(InvalidResponseError, match="invalid JSON"):
        http_client.get_json(ENDPOINT)
    response.json.side_effect = None
    response.json.return_value = []
    with pytest.raises(InvalidResponseError, match="JSON object"):
        http_client.get_json(ENDPOINT)


@pytest.mark.parametrize("url", [
    "https://evil.example/api/v2/help_center/articles", "http://support.optisigns.com/api/v2/help_center/articles",
    "https://user:password@support.optisigns.com/api/v2/help_center/articles",
    "https://support.optisigns.com:444/api/v2/help_center/articles", "/hc/en-us",
    "/api/v2/help_center/%2e%2e/users", "/api/v2/help_center/articles#fragment",
    "https://[invalid", "https://support.optisigns.com:invalid/api/v2/help_center/articles", None, "",
])
def test_untrusted_pagination_urls_are_rejected_before_request(http_client, http_session, url):
    with pytest.raises(HelpCenterError):
        http_client.get_json(url)
    http_session.get.assert_not_called()


def test_request_interval_throttles_sequential_calls(http_client, http_session, http_response, fake_clock):
    http_client.request_interval = 0.5
    http_session.get.return_value = http_response()

    http_client.get_json(ENDPOINT)
    http_client.get_json(ENDPOINT)

    assert fake_clock.sleeps == [0.5]


def test_owned_session_disables_environment_credentials_and_is_closed(monkeypatch):
    session = MagicMock()
    monkeypatch.setattr(requests, "Session", lambda: session)

    with HelpCenterClient() as client:
        assert client.session is session
        assert session.trust_env is False

    session.close.assert_called_once()


@pytest.mark.parametrize("locale", ["../users", "en-us?admin=true", "", None])
def test_invalid_locale_is_rejected(locale):
    with pytest.raises(ValueError):
        articles_path(locale)


@pytest.mark.parametrize("kwargs", [
    {"timeout": (0, 30)}, {"timeout": (5, float("inf"))}, {"max_retries": -1},
    {"max_retries": True}, {"request_interval": -1}, {"max_retry_wait": 0},
])
def test_invalid_client_configuration_is_rejected(kwargs):
    with pytest.raises(ValueError):
        HelpCenterClient(**kwargs)


def test_server_errors_stop_after_retry_budget(http_client, http_session, http_response):
    http_session.get.return_value = http_response(status=503)

    with pytest.raises(HelpCenterHTTPError) as caught:
        http_client.get_json(ENDPOINT)

    assert caught.value.status_code == 503
    assert http_session.get.call_count == 4


def test_unexpected_transport_error_is_safe_and_not_retried(http_client, http_session):
    http_session.get.side_effect = requests.RequestException("private transport detail")

    with pytest.raises(HelpCenterError) as caught:
        http_client.get_json(ENDPOINT)

    assert "private" not in str(caught.value)
    assert http_session.get.call_count == 1
