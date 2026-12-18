"""Public Help Center article discovery and fetching; no cleaning or indexing."""


class HelpCenterError(RuntimeError):
    """A safe, actionable crawler error without raw HTTP response bodies."""


class InvalidResponseError(HelpCenterError):
    """An HTTP success did not contain the expected API/article data."""


class HelpCenterHTTPError(HelpCenterError):
    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(f"Help Center HTTP {status_code}")


class ArticleNotFoundError(HelpCenterHTTPError):
    """The requested resource returned HTTP 404 or 410."""


class RateLimitError(HelpCenterError):
    """Rate limiting exhausted the retry count or wait budget."""
