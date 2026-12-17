"""Gemini-managed File Search storage, indexing, and retrieval."""


class FileSearchError(RuntimeError):
    """An actionable error safe to display without raw API payloads."""
