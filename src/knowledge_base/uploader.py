"""Idempotent Markdown upload with resumable indexing operations."""

from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path
import time

from google import genai
from google.genai import types

from . import FileSearchError
from src.daily.runtime import check_deadline

LOGGER = logging.getLogger(__name__)
MAX_TOKENS = 200
OVERLAP_TOKENS = 20


@dataclass(frozen=True)
class UploadResult:
    document_name: str
    uploaded: bool


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(path)


def upload_markdown(
    client: genai.Client,
    store_name: str,
    file_path: Path,
    state_path: Path,
    timeout_seconds: float = 180,
    poll_seconds: float = 2,
    checkpoint=None,
    defer_completion=False,
    job_deadline=None,
) -> UploadResult:
    """Skip identical remote content; resume pending operations after timeout.

    A submitting marker blocks automatic retries after an ambiguous upload error.
    The test runner locks this state across processes. No remote data is deleted.
    Daily Job may defer poll/completion callbacks to its final atomic Article
    checkpoint; submitting and initial operation-ID callbacks are never deferred.
    """
    if timeout_seconds <= 0 or poll_seconds <= 0:
        raise ValueError("Timeout and polling interval must be positive.")
    if file_path.suffix.lower() != ".md":
        raise FileSearchError("Chỉ hỗ trợ fixture Markdown (.md).")
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
    display_name = f"optibot-sha256-{digest}.md"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    def persist(*, durable=True):
        nonlocal deadline
        _save_state(state_path, state)
        if checkpoint and durable:
            started = time.monotonic()
            try:
                checkpoint()
            finally:
                # GitHub pacing/pruning is not Gemini indexing time.
                deadline += time.monotonic() - started
    key = f"{store_name}:{digest}"
    entry = state.get(key, {})
    deadline = time.monotonic() + timeout_seconds
    LOGGER.info("Chunking config: max_tokens_per_chunk=%d, max_overlap_tokens=%d",
                MAX_TOKENS, OVERLAP_TOKENS)
    LOGGER.info("Actual chunk count: unavailable in this API response; no local estimate used.")

    def pause():
        check_deadline(job_deadline, clock=time.monotonic)
        remaining = deadline - time.monotonic()
        if job_deadline is not None:
            remaining = min(remaining, job_deadline - time.monotonic())
        if remaining <= 0:
            raise FileSearchError("Indexing timeout; giữ state và chạy lại để tiếp tục, không upload lại.")
        time.sleep(min(poll_seconds, remaining))

    def wait_document(document):
        while True:
            status = getattr(document.state, "value", document.state)
            LOGGER.info("Indexing document %s: %s", document.name, status)
            if status == "STATE_ACTIVE":
                return document.name
            if status == "STATE_FAILED":
                raise FileSearchError("Indexing thất bại; giữ document để kiểm tra, không tự upload lại.")
            pause()
            document = client.file_search_stores.documents.get(name=document.name)

    # Server-side identity works even if the local operation file was lost.
    check_deadline(job_deadline, clock=time.monotonic)
    documents = list(client.file_search_stores.documents.list(parent=store_name))
    matches = [doc for doc in documents if doc.display_name == display_name or any(
        item.key == "sha256" and item.string_value == digest
        for item in (doc.custom_metadata or [])
    )]
    if matches:
        document_name = wait_document(matches[0])
        state[key] = {"document_name": document_name, "status": "active"}
        persist(durable=not defer_completion)
        LOGGER.info("Skip duplicate: %s", file_path.name)
        return UploadResult(document_name, False)

    uploaded = False
    if entry.get("operation"):
        operation = types.UploadToFileSearchStoreOperation.model_validate(entry["operation"])
        LOGGER.info("Resuming indexing operation: %s", operation.name)
    elif entry:
        raise FileSearchError(
            "Upload trước có trạng thái chưa xác định hoặc document không còn thấy. "
            "Kiểm tra store/state trước khi retry; không tự upload trùng."
        )
    else:
        # Save BEFORE sending so an interrupted/ambiguous request is not retried blindly.
        state[key] = {"status": "submitting"}
        persist()
        check_deadline(job_deadline, clock=time.monotonic)
        operation = client.file_search_stores.upload_to_file_search_store(
            file=str(file_path),
            file_search_store_name=store_name,
            config={
                "display_name": display_name,
                "mime_type": "text/markdown",
                "custom_metadata": [{"key": "sha256", "string_value": digest}],
                "chunking_config": {"white_space_config": {
                    "max_tokens_per_chunk": MAX_TOKENS,
                    "max_overlap_tokens": OVERLAP_TOKENS,
                }},
            },
        )
        uploaded = True
        state[key] = {"status": "indexing", "operation": operation.model_dump(mode="json")}
        persist()

    while not operation.done:
        LOGGER.info("Indexing operation %s: pending", operation.name)
        pause()
        operation = client.operations.get(operation)
        state[key] = {"status": "indexing", "operation": operation.model_dump(mode="json")}
        persist(durable=not defer_completion)
    if operation.error:
        raise FileSearchError("Operation indexing thất bại; không in payload API để bảo vệ secret.")
    if not operation.response or not operation.response.document_name:
        raise FileSearchError("Operation hoàn tất nhưng thiếu document_name; giữ state để kiểm tra.")
    document = client.file_search_stores.documents.get(name=operation.response.document_name)
    document_name = wait_document(document)
    state[key] = {"document_name": document_name, "status": "active"}
    persist(durable=not defer_completion)
    LOGGER.info("Indexing: complete")
    return UploadResult(document_name, uploaded)
