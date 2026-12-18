"""Validated API article data. HTML is preserved unchanged, not converted."""

from dataclasses import asdict, dataclass
from datetime import datetime
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit

from . import InvalidResponseError


class _VisibleText(HTMLParser):
    """Read text only to validate/preview content; never modify stored HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "template"} and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)


@dataclass(frozen=True)
class ArticleReference:
    id: int
    title: str
    url: str
    updated_at: str

    @classmethod
    def from_api(cls, payload: dict):
        if not isinstance(payload, dict):
            raise InvalidResponseError("Article metadata must be a JSON object")
        article_id = payload.get("id")
        if type(article_id) is not int or article_id <= 0:
            raise InvalidResponseError("Article ID must be a positive integer")
        title, url, updated = (payload.get(key) for key in ("title", "html_url", "updated_at"))
        if not isinstance(title, str) or not title.strip():
            raise InvalidResponseError("Article title is missing")
        if not isinstance(url, str):
            raise InvalidResponseError("Article public URL is missing")
        try:
            parsed = urlsplit(url)
        except ValueError:
            raise InvalidResponseError("Article public URL is malformed") from None
        match = re.fullmatch(r"/hc/[a-z0-9-]+/articles/(\d+)(?:-[^/]+)?/?", parsed.path)
        if (parsed.scheme != "https" or parsed.netloc != "support.optisigns.com"
                or not match or int(match.group(1)) != article_id):
            raise InvalidResponseError("Article public URL must match its OptiSigns article ID")
        try:
            timestamp = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise InvalidResponseError("Article updated_at must be an ISO timestamp with timezone") from None
        if payload.get("draft") is True:
            raise InvalidResponseError("Draft articles are outside this public crawl")
        return cls(article_id, title.strip(), url, updated)


@dataclass(frozen=True)
class Article(ArticleReference):
    html_content: str

    @classmethod
    def from_api(cls, payload: dict):
        metadata = ArticleReference.from_api(payload)
        body = payload.get("body")
        if not isinstance(body, str) or not body.strip():
            raise InvalidResponseError("Article HTML body is missing or empty")
        article = cls(**asdict(metadata), html_content=body)
        if not article.visible_text:
            raise InvalidResponseError("Article HTML contains no readable article text")
        return article

    @property
    def visible_text(self) -> str:
        parser = _VisibleText()
        parser.feed(self.html_content)
        parser.close()
        return " ".join(" ".join(parser.parts).split())
