"""CLI configuration and secret redaction, with mocked SDK and ingestion."""

import json
import sys
from unittest.mock import Mock

from scripts import ingest_knowledge_base as runner


def test_missing_configuration_exits_without_creating_sdk_client(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "load_dotenv", lambda path: False)
    monkeypatch.setattr(sys, "argv", ["ingest", "--manifest", "manifest.json"])
    assert runner.main() == 1
    assert "no new Store" in capsys.readouterr().err
    assert not (tmp_path / ".file_search_test.lock").exists()


def test_cli_redacts_response_secret_and_releases_shared_lock(client, tmp_path, monkeypatch, capsys):
    key = "unit-test-key-not-a-real-secret"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.setenv("GEMINI_FILE_SEARCH_STORE_NAME", "fileSearchStores/existing")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "load_dotenv", lambda path: False)
    client.__enter__.return_value = client
    monkeypatch.setattr(runner.genai, "Client", Mock(return_value=client))
    report = {"store_name": "fileSearchStores/existing", "total_input": 30, "active": 30,
              "uploaded_new": 0, "skipped": 30, "failed": 0, "pending": 0,
              "youtube_mentions": [], "youtube_coverage": "unverified"}
    monkeypatch.setattr(runner, "ingest_manifest", Mock(return_value=report))
    monkeypatch.setattr(runner, "verify_query", Mock(return_value={"answer": key, "expected_article_cited": True}))
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["ingest", "--manifest", "manifest.json", "--report", str(output), "--verify-query"])

    assert runner.main() == 0

    assert key not in capsys.readouterr().out
    assert json.loads((tmp_path / "report-query.json").read_text(encoding="utf-8"))["answer"] == "[REDACTED]"
    assert not (tmp_path / ".file_search_test.lock").exists()
