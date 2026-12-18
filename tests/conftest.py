"""Offline safeguards and shared test doubles; never load repository secrets."""

import builtins
import io
import os
from pathlib import Path
import socket
from unittest.mock import MagicMock

from google import genai
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolate_tests(monkeypatch, tmp_path):
    """Each test gets a clean environment, isolated cwd, and no network/SDK client."""
    # Also isolate variables written directly by dotenv or production helpers.
    monkeypatch.setattr(os, "environ", dict(os.environ))
    for name in (
        "GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL",
        "GEMINI_FILE_SEARCH_STORE_NAME", "GOOGLE_GENAI_USE_VERTEXAI",
        "API_KEY", "DAILY_STATE_BACKEND", "GITHUB_REPOSITORY", "GITHUB_TOKEN", "GH_TOKEN", "GITHUB_SHA",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("Unit tests must mock Gemini and must not access the network")

    monkeypatch.setattr(genai, "Client", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)

    # Temporary .env fixtures are allowed; the developer's real file is not.
    protected = {ROOT / ".env", ROOT / "data/.file_search_state.json"}
    original_open = builtins.open
    original_io_open = io.open

    def guard_open(opener):
        def guarded(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)):
                if Path(os.fsdecode(file)).resolve() in protected:
                    raise AssertionError("Unit tests must not read or write repository runtime files")
            return opener(file, *args, **kwargs)
        return guarded

    monkeypatch.setattr(builtins, "open", guard_open(original_open))
    monkeypatch.setattr(io, "open", guard_open(original_io_open))


@pytest.fixture
def client():
    fake = MagicMock(name="gemini_client")
    fake.file_search_stores.list.return_value = []
    fake.file_search_stores.documents.list.return_value = []
    return fake
