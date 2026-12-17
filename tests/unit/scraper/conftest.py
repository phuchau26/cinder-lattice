"""HTTP responses and clock fakes; root fixtures still prohibit real network IO."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.scraper.client import HelpCenterClient


@pytest.fixture
def api_article():
    def payload(article_id=1):
        return {
            "id": article_id, "title": f"Configure test player {article_id}",
            "html_url": f"https://support.optisigns.com/hc/en-us/articles/{article_id}-Configure-test-player",
            "updated_at": "2026-12-16T16:51:43Z", "draft": False,
            "body": '<h2>Configure player</h2><p>Open the settings menu and connect the player to your account. '
                    'Then choose a display and save your changes.</p><a href="../related">Related article</a>'
                    '<pre><code>echo example</code></pre>',
        }
    return payload


@pytest.fixture
def http_response():
    def response(payload=None, status=200, headers=None):
        fake = MagicMock(name="http_response")
        fake.status_code = status
        fake.headers = {"Content-Type": "application/json", **(headers or {})}
        fake.json.return_value = payload if payload is not None else {"ok": True}
        return fake
    return response


@pytest.fixture
def http_session():
    return MagicMock(name="requests_session")


@pytest.fixture
def fake_clock():
    state = SimpleNamespace(value=0.0, sleeps=[])

    def sleep(seconds):
        state.sleeps.append(seconds)
        state.value += seconds

    state.sleep = sleep
    return state


@pytest.fixture
def http_client(http_session, fake_clock):
    return HelpCenterClient(
        session=http_session, sleep=fake_clock.sleep, clock=lambda: fake_clock.value,
        now=lambda: datetime(2026, 12, 17, tzinfo=timezone.utc), request_interval=0,
    )
