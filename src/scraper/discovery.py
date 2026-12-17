"""Bounded article discovery using Zendesk cursor or legacy offset pagination."""

from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from . import HelpCenterError, InvalidResponseError
from .client import HelpCenterClient, articles_path
from .models import ArticleReference


@dataclass(frozen=True)
class DiscoveryResult:
    articles: list[ArticleReference]
    pages_fetched: int
    duplicates_skipped: int
    more_available: bool


def _next_page(payload: dict):
    if "meta" in payload or "links" in payload:
        meta, links = payload.get("meta"), payload.get("links")
        if not isinstance(meta, dict) or not isinstance(links, dict) or type(meta.get("has_more")) is not bool:
            raise InvalidResponseError("Invalid cursor pagination metadata")
        if not meta["has_more"]:
            return None
        next_url = links.get("next")
        if not isinstance(next_url, str) or not next_url:
            raise InvalidResponseError("Cursor pagination claims more results but has no next URL")
        return next_url
    if "next_page" not in payload:
        raise InvalidResponseError("Article list is missing pagination metadata")
    next_url = payload["next_page"]
    if next_url is not None and (not isinstance(next_url, str) or not next_url):
        raise InvalidResponseError("Invalid offset pagination URL")
    return next_url


def discover_articles(
    client: HelpCenterClient, *, limit=3, page_size=3, max_pages=100,
    locale="en-us", on_page=None,
) -> DiscoveryResult:
    """Return unique metadata, not a claim that all Help Center articles were found."""
    if any(type(value) is not int or value < 1 for value in (limit, page_size, max_pages)) or page_size > 100:
        raise ValueError("Positive integer limits required; page_size must not exceed 100")
    current = client.resolve_url(articles_path(locale) + ".json")
    params = {"page[size]": page_size, "sort_by": "updated_at", "sort_order": "desc"}
    articles, seen_ids, seen_urls, seen_pages = [], set(), set(), set()
    duplicates = 0
    for page_number in range(1, max_pages + 1):
        parsed = urlsplit(current)
        query = parse_qsl(parsed.query, keep_blank_values=True) + list((params or {}).items())
        identity = (parsed.path, urlencode(sorted(query)))
        if identity in seen_pages:
            raise HelpCenterError("Pagination loop detected; stopping discovery")
        seen_pages.add(identity)
        payload = client.get_json(current, params=params)
        if on_page:
            on_page(page_number, payload)
        rows = payload.get("articles")
        if not isinstance(rows, list):
            raise InvalidResponseError("Expected an articles list, not an error/login payload")
        next_url = _next_page(payload)
        for index, row in enumerate(rows):
            article = ArticleReference.from_api(row)
            if article.id in seen_ids or article.url in seen_urls:
                duplicates += 1
                continue
            seen_ids.add(article.id)
            seen_urls.add(article.url)
            articles.append(article)
            if len(articles) == limit:
                return DiscoveryResult(articles, page_number, duplicates, bool(next_url) or index < len(rows) - 1)
        if not next_url:
            return DiscoveryResult(articles, page_number, duplicates, False)
        current = client.resolve_url(urljoin(current, next_url))
        params = None
    raise HelpCenterError("Discovery max_pages reached before the requested limit/end")
