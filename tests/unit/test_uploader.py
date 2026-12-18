"""Markdown identity, upload state transitions, and indexing recovery."""

import hashlib
import json
from types import SimpleNamespace

from google.genai import types
import pytest

from src.knowledge_base import FileSearchError
from src.knowledge_base import uploader

STORE = "fileSearchStores/unit-store"
DOCUMENT = f"{STORE}/documents/fixture"


def operation(done=True, error=None, response=True):
    return types.UploadToFileSearchStoreOperation(
        name=f"{STORE}/upload/operations/unit-operation",
        done=done,
        error=error,
        response={"document_name": DOCUMENT} if done and not error and response else None,
    )


@pytest.fixture
def case(tmp_path, client, monkeypatch):
    path = tmp_path / "article.md"
    path.write_text("# Test article\nA unique recovery code.\n", encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    clock = SimpleNamespace(now=0.0, sleeps=[])

    def sleep(seconds):
        clock.sleeps.append(seconds)
        clock.now += seconds

    monkeypatch.setattr(uploader, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
    document = types.Document(name=DOCUMENT, state="STATE_ACTIVE")
    client.file_search_stores.documents.get.return_value = document
    client.file_search_stores.upload_to_file_search_store.return_value = operation()
    return SimpleNamespace(
        path=path, state=tmp_path / "state.json", digest=digest,
        key=f"{STORE}:{digest}", display=f"optibot-sha256-{digest}.md",
        document=document, clock=clock,
    )


def upload(client, case, **kwargs):
    return uploader.upload_markdown(client, STORE, case.path, case.state, **kwargs)


def saved(case):
    return json.loads(case.state.read_text(encoding="utf-8"))


def test_upload_hash_metadata_chunking_and_final_state(client, case):
    def accept_upload(**kwargs):
        # A durable marker must exist BEFORE a request may reach the server.
        assert saved(case)[case.key] == {"status": "submitting"}
        return operation()

    client.file_search_stores.upload_to_file_search_store.side_effect = accept_upload
    result = upload(client, case)

    assert result == uploader.UploadResult(DOCUMENT, True)
    client.file_search_stores.upload_to_file_search_store.assert_called_once_with(
        file=str(case.path), file_search_store_name=STORE,
        config={
            "display_name": case.display,
            "mime_type": "text/markdown",
            "custom_metadata": [{"key": "sha256", "string_value": case.digest}],
            "chunking_config": {"white_space_config": {
                "max_tokens_per_chunk": 200, "max_overlap_tokens": 20,
            }},
        },
    )
    assert saved(case) == {case.key: {"document_name": DOCUMENT, "status": "active"}}
    assert not case.state.with_suffix(".tmp").exists()


@pytest.mark.parametrize("filename", ["article.txt", "article.html", "article"])
def test_rejects_non_markdown_before_network_or_state_write(client, case, filename):
    case.path = case.path.with_name(filename)

    with pytest.raises(FileSearchError, match="Markdown"):
        upload(client, case)

    assert not case.state.exists()
    client.file_search_stores.documents.list.assert_not_called()
    client.file_search_stores.upload_to_file_search_store.assert_not_called()


@pytest.mark.parametrize("kwargs", [
    {"timeout_seconds": 0}, {"timeout_seconds": -1},
    {"poll_seconds": 0}, {"poll_seconds": -1},
])
def test_rejects_invalid_timeout_or_poll_interval(client, case, kwargs):
    with pytest.raises(ValueError, match="positive"):
        upload(client, case, **kwargs)

    client.file_search_stores.documents.list.assert_not_called()
    assert not case.state.exists()


@pytest.mark.parametrize("identity", ["display", "metadata"])
def test_skips_remote_duplicate_even_without_local_state(client, case, identity):
    document = types.Document(
        name=DOCUMENT, state="STATE_ACTIVE",
        display_name=case.display if identity == "display" else "renamed.md",
        custom_metadata=[{"key": "sha256", "string_value": case.digest}] if identity == "metadata" else [],
    )
    client.file_search_stores.documents.list.return_value = [document]

    result = upload(client, case)

    assert result == uploader.UploadResult(DOCUMENT, False)
    client.file_search_stores.documents.list.assert_called_once_with(parent=STORE)
    client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert saved(case)[case.key]["status"] == "active"


def test_polls_operation_and_persists_result(client, case):
    pending = operation(done=False)
    client.file_search_stores.upload_to_file_search_store.return_value = pending
    client.operations.get.side_effect = [operation(done=False), operation()]

    result = upload(client, case)

    assert result.uploaded is True
    assert client.operations.get.call_count == 2
    assert client.operations.get.call_args_list[0].args[0] is pending
    assert case.clock.sleeps == [2, 2]
    assert saved(case)[case.key]["document_name"] == DOCUMENT


@pytest.mark.parametrize("remote_duplicate", [False, True])
def test_waits_for_pending_document_to_become_active(client, case, remote_duplicate):
    pending = types.Document(name=DOCUMENT, state="STATE_PENDING", display_name=case.display)
    if remote_duplicate:
        client.file_search_stores.documents.list.return_value = [pending]
    else:
        client.file_search_stores.documents.get.side_effect = [pending, case.document]

    result = upload(client, case)

    assert result.document_name == DOCUMENT
    assert result.uploaded is not remote_duplicate
    assert case.clock.sleeps == [2]
    assert saved(case)[case.key]["status"] == "active"


@pytest.mark.parametrize("remote_duplicate", [False, True])
def test_failed_document_is_not_reported_active(client, case, remote_duplicate):
    failed = types.Document(name=DOCUMENT, state="STATE_FAILED", display_name=case.display)
    if remote_duplicate:
        client.file_search_stores.documents.list.return_value = [failed]
    client.file_search_stores.documents.get.return_value = failed

    with pytest.raises(FileSearchError, match="thất bại"):
        upload(client, case)

    assert not case.state.exists() or saved(case)[case.key]["status"] != "active"
    if remote_duplicate:
        client.file_search_stores.upload_to_file_search_store.assert_not_called()


def test_resumes_saved_operation_without_uploading(client, case):
    pending = operation(done=False)
    case.state.write_text(json.dumps({case.key: {
        "status": "indexing", "operation": pending.model_dump(mode="json"),
    }}), encoding="utf-8")
    client.operations.get.return_value = operation()

    result = upload(client, case)

    assert result == uploader.UploadResult(DOCUMENT, False)
    client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert client.operations.get.call_args.args[0].name == pending.name
    assert saved(case)[case.key] == {"document_name": DOCUMENT, "status": "active"}


def test_timeout_retains_operation_for_next_run(client, case):
    pending = operation(done=False)
    client.file_search_stores.upload_to_file_search_store.return_value = pending
    client.operations.get.return_value = pending

    with pytest.raises(FileSearchError, match="timeout"):
        upload(client, case, timeout_seconds=1)

    state = saved(case)[case.key]
    assert state["status"] == "indexing"
    assert state["operation"]["name"] == pending.name
    assert case.clock.sleeps == [1]
    client.operations.get.return_value = operation()
    assert upload(client, case).uploaded is False
    assert client.file_search_stores.upload_to_file_search_store.call_count == 1


def test_pending_document_times_out_without_uploading_duplicate(client, case):
    pending = types.Document(name=DOCUMENT, state="STATE_PENDING", display_name=case.display)
    client.file_search_stores.documents.list.return_value = [pending]
    client.file_search_stores.documents.get.return_value = pending

    with pytest.raises(FileSearchError, match="timeout"):
        upload(client, case, timeout_seconds=1)

    client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert not case.state.exists()


def test_submitting_marker_blocks_blind_retry(client, case):
    case.state.write_text(json.dumps({case.key: {"status": "submitting"}}), encoding="utf-8")

    with pytest.raises(FileSearchError, match="chưa xác định"):
        upload(client, case)

    assert saved(case)[case.key] == {"status": "submitting"}
    client.file_search_stores.upload_to_file_search_store.assert_not_called()


def test_ambiguous_upload_failure_leaves_submitting_marker(client, case):
    client.file_search_stores.upload_to_file_search_store.side_effect = TimeoutError("simulated")

    with pytest.raises(TimeoutError):
        upload(client, case)
    assert saved(case)[case.key] == {"status": "submitting"}
    with pytest.raises(FileSearchError, match="chưa xác định"):
        upload(client, case)
    assert client.file_search_stores.upload_to_file_search_store.call_count == 1


def test_operation_error_is_not_success(client, case):
    client.file_search_stores.upload_to_file_search_store.return_value = operation(error={"code": 400})

    with pytest.raises(FileSearchError, match="thất bại"):
        upload(client, case)

    assert saved(case)[case.key]["status"] == "indexing"
    client.file_search_stores.documents.get.assert_not_called()


def test_completed_operation_without_document_is_rejected(client, case):
    client.file_search_stores.upload_to_file_search_store.return_value = operation(response=False)

    with pytest.raises(FileSearchError, match="document_name"):
        upload(client, case)

    assert saved(case)[case.key]["status"] == "indexing"
    client.file_search_stores.documents.get.assert_not_called()


def test_atomic_state_save_creates_parent_and_preserves_unrelated_entries(tmp_path):
    path = tmp_path / "nested/state.json"
    state = {"other-store:hash": {"status": "active"}, "current:hash": {"status": "submitting"}}

    uploader._save_state(path, state)

    assert json.loads(path.read_text(encoding="utf-8")) == state
    assert not path.with_suffix(".tmp").exists()


def test_corrupt_state_stops_before_upload(client, case):
    case.state.write_text("not valid JSON", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        upload(client, case)

    client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert case.state.read_text(encoding="utf-8") == "not valid JSON"



def test_checkpoint_pruning_wait_does_not_consume_indexing_timeout(client,case):
    client.file_search_stores.upload_to_file_search_store.return_value=operation(done=False)
    client.operations.get.return_value=operation()
    calls=[]
    def checkpoint():
        calls.append(True);case.clock.now+=240
    result=upload(client,case,timeout_seconds=5,poll_seconds=1,checkpoint=checkpoint,defer_completion=True)
    assert result.document_name==DOCUMENT and len(calls)==2
    assert case.clock.sleeps==[1] and case.clock.now==481
    assert saved(case)[case.key]['status']=='active'


def test_job_deadline_blocks_submission_after_checkpoint_wait(client,case):
    from src.daily.errors import CheckpointError
    def checkpoint():case.clock.now+=240
    with pytest.raises(CheckpointError) as caught:
        upload(client,case,checkpoint=checkpoint,job_deadline=100)
    assert caught.value.details['category']=='runtime_budget'
    client.file_search_stores.upload_to_file_search_store.assert_not_called()
