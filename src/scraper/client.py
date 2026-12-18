"""Bounded, anonymous GET requests to the public OptiSigns Zendesk API."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import math
import re
import time
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import (
    ArticleNotFoundError, HelpCenterError, HelpCenterHTTPError,
    InvalidResponseError, RateLimitError,
)

BASE_URL = "https://support.optisigns.com"
LOGGER = logging.getLogger(__name__)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def articles_path(locale: str = "en-us") -> str:
    if not isinstance(locale, str) or not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", locale):
        raise ValueError("Invalid Help Center locale")
    return f"/api/v2/help_center/{locale}/articles"


class HelpCenterClient:
    def __init__(
        self, *, session=None, timeout=(5.0, 30.0), max_retries=3,
        backoff_factor=1.0, max_retry_wait=60.0, request_interval=0.5,
        sleep=time.sleep, clock=time.monotonic, now=None,
    ):
        if len(timeout) != 2 or any(not math.isfinite(value) or value <= 0 for value in timeout):
            raise ValueError("Connect/read timeouts must be positive and finite")
        if type(max_retries) is not int or max_retries < 0:
            raise ValueError("max_retries must be a nonnegative integer")
        if any(not math.isfinite(value) or value <= 0 for value in (backoff_factor, max_retry_wait)):
            raise ValueError("Retry backoff and wait budget must be positive and finite")
        if not math.isfinite(request_interval) or request_interval < 0:
            raise ValueError("request_interval must be nonnegative and finite")
        self.session = session if session is not None else requests.Session()
        self._owns_session = session is None
        # Do not read .netrc credentials, cookies from a browser, or proxy credentials.
        if self._owns_session:
            self.session.trust_env = False
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.max_retry_wait = max_retry_wait
        self.request_interval = request_interval
        self.sleep = sleep
        self.clock = clock
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._last_request = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self._owns_session:
            self.session.close()

    def resolve_url(self, path_or_url: str) -> str:
        if not isinstance(path_or_url, str) or not path_or_url:
            raise HelpCenterError("API URL must be a nonempty string")
        try:
            url = urljoin(BASE_URL + "/", path_or_url)
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            raise HelpCenterError("Invalid API URL") from None
        if (parsed.scheme != "https" or parsed.hostname != "support.optisigns.com"
                or port not in (None, 443) or parsed.username or parsed.password
                or parsed.fragment or not parsed.path.startswith("/api/v2/help_center/")
                or ".." in unquote(parsed.path).split("/")):
            raise HelpCenterError("Refusing a URL outside the public OptiSigns Help Center API")
        return url

    def _throttle(self):
        if self._last_request is not None:
            wait = self.request_interval - (self.clock() - self._last_request)
            if wait > 0:
                self.sleep(wait)
        self._last_request = self.clock()

    def _retry_delay(self, retry_after, attempt):
        delay = None
        if retry_after:
            try:
                delay = float(retry_after)
            except (TypeError, ValueError):
                try:
                    target = parsedate_to_datetime(retry_after)
                    if target.tzinfo is None:
                        target = target.replace(tzinfo=timezone.utc)
                    delay = max(0.0, (target - self.now()).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
        if delay is None or not math.isfinite(delay) or delay < 0:
            delay = min(self.backoff_factor * 2 ** attempt, self.max_retry_wait)
        return delay

    def get_json(self, path_or_url: str, *, params=None) -> dict:
        url = self.resolve_url(path_or_url)
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                response = self.session.get(
                    url, params=params, timeout=self.timeout, allow_redirects=False,
                    headers={"Accept": "application/json", "User-Agent": "OptiBotMiniClone/0.1 (public Help Center API crawler)"},
                )
            except (requests.Timeout, requests.ConnectionError):
                if attempt == self.max_retries:
                    raise HelpCenterError("Help Center timeout/network failure; retries exhausted") from None
                delay = self._retry_delay(None, attempt)
                LOGGER.warning("Help Center network retry %d in %.1fs", attempt + 1, delay)
                self.sleep(delay)
                continue
            except requests.RequestException:
                raise HelpCenterError("Help Center request failed") from None

            retry_delay = None
            try:
                status = response.status_code
                if status in (404, 410):
                    raise ArticleNotFoundError(status)
                if status in RETRYABLE_STATUSES:
                    if attempt == self.max_retries:
                        if status == 429:
                            raise RateLimitError("HTTP 429: retries exhausted; retry the crawl later")
                        raise HelpCenterHTTPError(status)
                    retry_delay = self._retry_delay(response.headers.get("Retry-After"), attempt)
                    if retry_delay > self.max_retry_wait:
                        if status == 429:
                            raise RateLimitError("HTTP 429: Retry-After exceeds the wait budget; retry later")
                        raise HelpCenterError("Server Retry-After exceeds the wait budget; retry later")
                    LOGGER.warning("Help Center HTTP %d; retry %d in %.1fs", status, attempt + 1, retry_delay)
                elif status != 200:
                    raise HelpCenterHTTPError(status)
                else:
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    if content_type != "application/json" and not content_type.endswith("+json"):
                        raise InvalidResponseError("Expected API JSON; received a non-JSON response (possibly a login/challenge page)")
                    try:
                        payload = response.json()
                    except ValueError:
                        raise InvalidResponseError("Help Center returned invalid JSON") from None
                    if not isinstance(payload, dict):
                        raise InvalidResponseError("Expected a JSON object from Help Center")
                    return payload
            finally:
                response.close()
            if retry_delay is not None:
                self.sleep(retry_delay)
        raise HelpCenterError("Help Center retry loop exhausted")
