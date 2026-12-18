"""Structured checkpoint diagnostics with an explicit response-header allowlist."""

import os
import re
from urllib.parse import quote, quote_plus

from src.knowledge_base import FileSearchError

SAFE_HEADERS = {
    'retry-after', 'x-ratelimit-limit', 'x-ratelimit-remaining',
    'x-ratelimit-reset', 'x-ratelimit-resource', 'x-ratelimit-used',
    'x-github-request-id', 'date',
}


def sanitize(value, secrets=()):
    text = str(value)
    values = list(secrets) + [value for key, value in os.environ.items()
                             if re.search(r'KEY|TOKEN|SECRET|PASSWORD', key, re.I)]
    for secret in sorted((str(v) for v in values if v), key=len, reverse=True):
        for variant in {secret, quote(secret, safe=''), quote_plus(secret)}:
            text = text.replace(variant, '[REDACTED]')
    text = re.sub(r'AIza[\w-]{35}|gh[pousr]_[A-Za-z0-9]+|github_pat_[\w]+', '[REDACTED]', text)
    text = re.sub(r'(?i)Bearer\s+[^\s,;]+', 'Bearer [REDACTED]', text)
    text = re.sub(r'(?i)((?:authorization|proxy-authorization|cookie|set-cookie|x-goog-api-key|api[_ -]?key|token|password)\s*[:=]\s*)[^\r\n,;]+', r'\1[REDACTED]', text)
    return ' '.join(text.split())[:500]


def safe_headers(headers, secrets=()):
    return {str(k).lower(): sanitize(v, secrets) for k, v in headers.items()
            if str(k).lower() in SAFE_HEADERS}


class CheckpointError(FileSearchError):
    def __init__(self, message, *, category='checkpoint', status=None,
                 original_type=None, headers=None, method=None, endpoint=None, secrets=()):
        self.code = status
        self.details = {
            'category': category, 'http_status': status,
            'original_exception_type': original_type or type(self).__name__,
            'message': sanitize(message, secrets),
            'headers': safe_headers(headers or {}, secrets),
            'method': method, 'endpoint': sanitize(endpoint, secrets) if endpoint else None,
        }
        super().__init__(self.details['message'])

    @classmethod
    def unexpected(cls, error):
        # Retain the cause in memory; never serialize a traceback or request headers.
        response = getattr(error, 'response', None)
        return cls(str(error), category='unexpected', original_type=type(error).__name__,
                   status=getattr(response, 'status_code', None),
                   headers=getattr(response, 'headers', {}) if response is not None else {})
