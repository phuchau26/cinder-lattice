"""The smoke CLI is exercised with mocked HTTP; it must preserve raw data."""

import json
import sys

import pytest

from scripts import crawl_help_center as runner


@pytest.fixture
def run_smoke(monkeypatch, http_client, tmp_path):
    output = tmp_path / "staging"
    monkeypatch.setattr(runner, "HelpCenterClient", lambda: http_client)
    monkeypatch.setattr(sys, "argv", ["crawl_help_center", "--output-dir", str(output)])
    return output


def responses(http_response, api_article, *, missing=False, short=False):
    articles = [api_article(index) for index in (1, 2, 3)]
    listing = {"articles": articles, "meta": {"has_more": False}, "links": {"next": None}}
    individual = [{"article": dict(article)} for article in articles]
    if short:
        individual[0]["article"]["body"] = "<p>Short.</p>"
    replies = [http_response(listing)]
    replies.extend(http_response(payload, status=404 if missing and index == 0 else 200)
                   for index, payload in enumerate(individual))
    return replies, listing, individual


def read_report(output):
    directory, = output.iterdir()
    return directory, json.loads((directory / "manifest.json").read_text(encoding="utf-8"))


def test_three_article_smoke_preserves_raw_payloads_and_normalized_html(run_smoke, http_session, http_response, api_article):
    replies, listing, individual = responses(http_response, api_article)
    http_session.get.side_effect = replies

    assert runner.main() == 0

    directory, report = read_report(run_smoke)
    assert (report["discovered"], report["fetched"], report["missing"], report["failed"]) == (3, 3, 0, 0)
    assert report["success"] is True
    assert report["pages_fetched"] == 1
    assert json.loads((directory / "discovery/page_001.json").read_text(encoding="utf-8")) == listing
    for index, payload in enumerate(individual, 1):
        assert json.loads((directory / f"raw/{index}.json").read_text(encoding="utf-8")) == payload
        article = json.loads((directory / f"articles/{index}.json").read_text(encoding="utf-8"))
        assert article["html_content"] == payload["article"]["body"]
    assert http_session.get.call_count == 4


def test_missing_article_is_reported_without_stopping_other_fetches(run_smoke, http_session, http_response, api_article):
    http_session.get.side_effect = responses(http_response, api_article, missing=True)[0]

    assert runner.main() == 1

    directory, report = read_report(run_smoke)
    assert (report["fetched"], report["missing"], report["failed"]) == (2, 1, 0)
    assert report["errors"] == [{"id": 1, "kind": "not_found"}]
    assert not (directory / "articles/1.json").exists()
    assert http_session.get.call_count == 4


def test_short_content_is_not_treated_as_live_smoke_success(run_smoke, http_session, http_response, api_article):
    replies, _, individual = responses(http_response, api_article, short=True)
    http_session.get.side_effect = replies

    assert runner.main() == 1

    directory, report = read_report(run_smoke)
    assert report["failed"] == 1 and report["fetched"] == 2
    assert report["errors"][0]["kind"] == "fetch_failed"
    assert json.loads((directory / "raw/1.json").read_text(encoding="utf-8")) == individual[0]
    assert not (directory / "articles/1.json").exists()


def test_http_200_error_payload_does_not_pass_discovery(run_smoke, http_session, http_response):
    http_session.get.return_value = http_response({"error": "login required"})

    assert runner.main() == 1

    directory, report = read_report(run_smoke)
    assert report["success"] is False
    assert report["fetched"] == 0
    assert "articles list" in report["error"]
    assert (directory / "discovery/page_001.json").exists()


def test_cli_refuses_expansion_to_thirty_without_next_stage(run_smoke, http_session, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["crawl_help_center", "--limit", "30"])

    with pytest.raises(SystemExit) as caught:
        runner.main()

    assert caught.value.code == 2
    http_session.get.assert_not_called()
