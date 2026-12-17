"""Offline HTML-to-Markdown conversion of staged Help Center articles."""


class CleaningError(ValueError):
    """Invalid input or an output conflict requiring review; never delete source data."""
