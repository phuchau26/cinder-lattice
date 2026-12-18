"""Fetch individual public articles and validate actual JSON/HTML content."""

import logging

from . import ArticleNotFoundError, InvalidResponseError
from .client import HelpCenterClient, articles_path
from .models import Article

LOGGER = logging.getLogger(__name__)


def fetch_article(client: HelpCenterClient, article_id: int, *, locale="en-us", on_payload=None) -> Article | None:
    """Return None only for HTTP 404/410; other errors must reach the caller."""
    if type(article_id) is not int or article_id <= 0:
        raise ValueError("article_id must be a positive integer")
    try:
        payload = client.get_json(f"{articles_path(locale)}/{article_id}.json")
    except ArticleNotFoundError as error:
        LOGGER.warning("Article %d unavailable (HTTP %d)", article_id, error.status_code)
        return None
    if on_payload:
        on_payload(payload)
    article = Article.from_api(payload.get("article"))
    if article.id != article_id:
        raise InvalidResponseError("Fetched article ID does not match the requested ID")
    return article
