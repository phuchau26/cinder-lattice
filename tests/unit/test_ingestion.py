"""Manifest preflight, batch delegation, interruption and citation provenance; no API."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from google.genai import errors
import pytest

from src.knowledge_base import FileSearchError, ingestion
from src.knowledge_base.query import Citation, QueryResult
from src.knowledge_base.store_manager import EMBEDDING_MODEL
from src.knowledge_base.uploader import UploadResult
from src.knowledge_base import verification

STORE = "fileSearchStores/existing"


@pytest.fixture
def batch(tmp_path, client):
    articles = tmp_path / "articles"
    (articles / "manifests").mkdir(parents=True)
    entries = []
    for article_id in (1, 2):
        path = articles / f"{article_id}-article.md"
        path.write_text(
            f"# Article {article_id}\n\nArticle ID: {article_id}\n"
            f"Article URL: https://support.optisigns.com/hc/en-us/articles/{article_id}-Article\n"
            "Updated at: 2026-12-17T15:00:00Z\n\n---\n\nPublic article instructions.\n",
            encoding="utf-8",
        )
        entries.append({"id": article_id, "title": f"Article {article_id}", "output_path": str(path),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "status": "created"})
    manifest = articles / "manifests/manifest.json"
    manifest.write_text(json.dumps({"total_input": 2, "successful": 2, "failed": 0, "articles": entries}), encoding="utf-8")
    client.file_search_stores.get.return_value = SimpleNamespace(name=STORE, embedding_model=EMBEDDING_MODEL)
    return SimpleNamespace(manifest=manifest, entries=entries, state=tmp_path / "operations.json", report=tmp_path / "report.json")


def run(client, batch):
    return ingestion.ingest_manifest(client, STORE, batch.manifest, batch.state, batch.report, expected_count=2)


def test_preflight_binds_hash_metadata_and_relative_manifest_root(batch):
    files = ingestion.load_manifest(batch.manifest, expected_count=2)
    assert [item.id for item in files] == [1, 2]
    assert files[0].sha256 == batch.entries[0]["sha256"]
    assert files[0].article_url.endswith("/1-Article")
    assert files[0].display_name == f"optibot-sha256-{files[0].sha256}.md"


def test_changed_input_aborts_entire_batch_before_api(client, batch, monkeypatch):
    Path(batch.entries[1]["output_path"]).write_text("modified", encoding="utf-8")
    upload = Mock()
    monkeypatch.setattr(ingestion, "upload_markdown", upload)
    with pytest.raises(FileSearchError, match="hash mismatch"):
        run(client, batch)
    upload.assert_not_called()
    client.file_search_stores.get.assert_not_called()


def test_missing_file_aborts_before_api(client, batch):
    Path(batch.entries[0]["output_path"]).unlink()
    with pytest.raises(FileSearchError, match="Cannot read"):
        run(client, batch)
    client.file_search_stores.get.assert_not_called()


def test_wrong_count_or_duplicate_ids_are_rejected(batch):
    with pytest.raises(FileSearchError, match="expected number"):
        ingestion.load_manifest(batch.manifest)
    data = json.loads(batch.manifest.read_text(encoding="utf-8"))
    data["articles"][1]["id"] = 1
    batch.manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FileSearchError, match="duplicate"):
        ingestion.load_manifest(batch.manifest, expected_count=2)


def test_crlf_markdown_keeps_raw_hash_but_parses_metadata(batch):
    path = Path(batch.entries[0]["output_path"])
    content = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    path.write_bytes(content)
    data = json.loads(batch.manifest.read_text(encoding="utf-8"))
    data["articles"][0]["sha256"] = hashlib.sha256(content).hexdigest()
    batch.manifest.write_text(json.dumps(data), encoding="utf-8")
    files = ingestion.load_manifest(batch.manifest, expected_count=2)
    assert files[0].sha256 == hashlib.sha256(content).hexdigest()
    assert files[0].article_url.endswith("/1-Article")


@pytest.mark.parametrize("store", ["", "not-a-store", None])
def test_missing_store_never_creates_one(client, batch, store):
    with pytest.raises(FileSearchError, match="configured"):
        ingestion.ingest_manifest(client, store, batch.manifest, batch.state, batch.report, expected_count=2)
    client.file_search_stores.create.assert_not_called()
    client.file_search_stores.get.assert_not_called()


def test_incompatible_embedding_does_not_create_replacement(client, batch):
    client.file_search_stores.get.return_value.embedding_model = "models/other"
    with pytest.raises(FileSearchError, match="incompatible"):
        run(client, batch)
    client.file_search_stores.create.assert_not_called()


def test_missing_remote_store_propagates_without_replacement(client, batch):
    client.file_search_stores.get.side_effect = errors.ClientError(404, {"error": {"message": "not found"}})
    with pytest.raises(errors.ClientError):
        run(client, batch)
    client.file_search_stores.create.assert_not_called()


def test_batch_reuses_uploader_and_saves_progress_before_and_after_each_file(client, batch, monkeypatch):
    calls = []
    def upload(sdk, name, path, state_path, *, timeout_seconds):
        checkpoint = json.loads(batch.report.read_text(encoding="utf-8"))
        assert checkpoint["files"][len(calls)]["status"] == "indexing"
        assert sdk is client and name == STORE and state_path == batch.state and timeout_seconds == 180
        calls.append(path)
        return UploadResult(f"{STORE}/documents/{len(calls)}", len(calls) == 1)
    monkeypatch.setattr(ingestion, "upload_markdown", upload)

    report = run(client, batch)

    assert (report["active"], report["uploaded_new"], report["skipped"], report["failed"], report["pending"]) == (2, 1, 1, 0, 0)
    assert json.loads(batch.report.read_text(encoding="utf-8")) == report
    assert calls == [Path(entry["output_path"]) for entry in batch.entries]
    client.file_search_stores.create.assert_not_called()
    client.file_search_stores.delete.assert_not_called()


def test_partial_failure_is_safe_and_does_not_erase_active_results(client, batch, monkeypatch):
    monkeypatch.setattr(ingestion, "upload_markdown", Mock(side_effect=[TimeoutError("sensitive payload"), UploadResult("doc2", True)]))
    report = run(client, batch)
    assert (report["active"], report["failed"], report["pending"]) == (1, 1, 0)
    assert "sensitive payload" not in batch.report.read_text(encoding="utf-8")
    assert report["files"][1]["status"] == "ACTIVE"


def test_quota_failure_stops_without_sending_remaining_uploads(client, batch, monkeypatch):
    upload = Mock(side_effect=errors.ClientError(429, {"error": {"message": "quota"}}))
    monkeypatch.setattr(ingestion, "upload_markdown", upload)
    report = run(client, batch)
    assert (report["active"], report["failed"], report["pending"]) == (0, 1, 1)
    assert report["files"][0]["error_code"] == 429
    assert upload.call_count == 1


def test_interruption_retains_checkpoint_and_rerun_reuses_completed_file(client, batch, monkeypatch):
    monkeypatch.setattr(ingestion, "upload_markdown", Mock(side_effect=[UploadResult("doc1", True), KeyboardInterrupt()]))
    with pytest.raises(KeyboardInterrupt):
        run(client, batch)
    checkpoint = json.loads(batch.report.read_text(encoding="utf-8"))
    assert checkpoint["active"] == 1 and checkpoint["files"][0]["document_name"] == "doc1"
    assert checkpoint["files"][1]["status"] == "indexing"
    monkeypatch.setattr(ingestion, "upload_markdown", Mock(side_effect=[UploadResult("doc1", False), UploadResult("doc2", True)]))
    report = run(client, batch)
    assert (report["active"], report["uploaded_new"], report["skipped"]) == (2, 1, 1)


@pytest.fixture
def report():
    return {"store_name": STORE, "files": [{"id": 1, "title": "Article", "status": "ACTIVE",
        "display_name": "optibot-sha256-test.md", "document_name": f"{STORE}/documents/doc1",
        "article_url": "https://support.optisigns.com/hc/en-us/articles/1-Article"}]}


@pytest.mark.parametrize("name", ["optibot-sha256-test.md", f"{STORE}/documents/doc1", "doc1"])
def test_hashed_or_remote_identity_resolves_original_url_without_claiming_native_url(report, name):
    result, = verification.resolve_citations([Citation(name, "An excerpt without the header")], report)
    assert result["article_id"] == 1 and result["article_url"] == report["files"][0]["article_url"]
    assert result["resolution"] == "ingestion_identity_map"
    assert result["source_contains_article_url"] is False


def test_unknown_citation_is_not_assigned_an_arbitrary_article(report):
    result, = verification.resolve_citations([Citation("fixture.md", "other content")], report)
    assert result["article_url"] is None and result["resolution"] == "unresolved"


def test_native_excerpt_url_is_reported_separately(report):
    source = "Article URL: " + report["files"][0]["article_url"]
    result, = verification.resolve_citations([Citation("doc1", source)], report)
    assert result["source_contains_article_url"] is True


def test_real_query_verification_requires_expected_article_citation(client, report, monkeypatch):
    query = Mock(return_value=QueryResult("Supported answer", [Citation("doc1", "source excerpt")]))
    monkeypatch.setattr(verification, "query_store", query)
    result = verification.verify_query(client, report, "question", 1)
    query.assert_called_once_with(client, STORE, "question")
    assert result["answer"] == "Supported answer" and result["expected_article_cited"] is True
    assert verification.verify_query(client, report, "question", 99)["expected_article_cited"] is False


def test_ingestion_file_metrics_are_additive_and_logged(client, batch, monkeypatch, caplog):
    import logging
    monkeypatch.setattr(ingestion, 'upload_markdown', Mock(side_effect=[UploadResult(STORE+'/documents/new', True), UploadResult(STORE+'/documents/old', False)]))
    with caplog.at_level(logging.INFO):
        report=run(client,batch)
    metrics=report['ingestion_metrics']
    assert (metrics['total_input_files'],metrics['successfully_indexed_files'],metrics['newly_indexed_files'],metrics['skipped_files'],metrics['failed_files'])==(2,2,1,1,0)
    assert metrics['actual_embedded_chunk_count'] is None
    assert metrics['max_tokens_per_chunk']==200 and metrics['max_overlap_tokens']==20
    assert 'estimated_chunk_count' not in metrics
    assert report['active']==2 and report['uploaded_new']==1  # Existing consumers remain compatible.
    assert json.loads(batch.report.read_text())['ingestion_metrics']==metrics
    assert '"actual_embedded_chunk_count": null' in caplog.text


def test_failed_ingestion_does_not_count_unconfirmed_indexing(client, batch, monkeypatch):
    monkeypatch.setattr(ingestion,'upload_markdown',Mock(side_effect=RuntimeError('not confirmed')))
    report=run(client,batch)
    assert report['ingestion_metrics']['successfully_indexed_files']==0
    assert report['ingestion_metrics']['newly_indexed_files']==0
    assert report['ingestion_metrics']['failed_files']==2
    assert report['ingestion_metrics']['actual_embedded_chunk_count'] is None
