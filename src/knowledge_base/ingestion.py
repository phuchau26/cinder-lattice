"""Ingest a validated Cleaner manifest through the existing resumable uploader."""

from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import urlsplit

from google.genai import errors

from . import FileSearchError
from .store_manager import EMBEDDING_MODEL
from .uploader import upload_markdown
from .metrics import file_metrics, log_metrics

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestionFile:
    id: int
    title: str
    path: Path
    sha256: str
    article_url: str

    @property
    def display_name(self):
        return f"optibot-sha256-{self.sha256}.md"


def load_manifest(manifest_path: Path, *, expected_count=30) -> list[IngestionFile]:
    """Preflight ALL inputs before making any remote mutation."""
    path = Path(manifest_path).resolve()
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        entries = manifest["articles"]
    except (OSError, ValueError, KeyError, TypeError):
        raise FileSearchError("Cannot read a valid Cleaner manifest") from None
    if (not isinstance(entries, list) or len(entries) != expected_count
            or manifest.get("successful") != expected_count or manifest.get("failed") != 0
            or manifest.get("total_input") != expected_count):
        raise FileSearchError("Cleaner manifest must describe the expected number of successful articles")
    article_root = path.parent.parent if path.parent.name == "manifests" else path.parent
    files, seen_ids, seen_hashes = [], set(), set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise FileSearchError("Malformed Cleaner manifest entry")
        article_id, title, destination = (entry.get(key) for key in ("id", "title", "output_path"))
        if (type(article_id) is not int or article_id <= 0 or article_id in seen_ids
                or not isinstance(title, str) or not title.strip() or not isinstance(destination, str)
                or entry.get("status") not in {"created", "reused"}):
            raise FileSearchError("Invalid or duplicate Article metadata in Cleaner manifest")
        # Cleaner manifests can contain Windows absolute paths; relocate only by
        # basename within the manifest's article root and verify the recorded hash.
        filename = PureWindowsPath(destination).name if "\\" in destination else Path(destination).name
        candidate = article_root / filename
        if (not filename.startswith(f"{article_id}-") or candidate.suffix != ".md"
                or not candidate.resolve().is_relative_to(article_root) or candidate.is_symlink()):
            raise FileSearchError("Manifest Markdown path is invalid or outside its article directory")
        try:
            content = candidate.read_bytes()
            text = content.decode("utf-8").replace("\r\n", "\n")
        except (OSError, ValueError):
            raise FileSearchError("Cannot read UTF-8 Markdown from Cleaner output") from None
        digest = hashlib.sha256(content).hexdigest()
        if digest != entry.get("sha256") or digest in seen_hashes:
            raise FileSearchError("Markdown hash mismatch or duplicate content; no upload was started")
        id_line = re.search(r"^Article ID: (\d+)$", text, re.M)
        url_line = re.search(r"^Article URL: (\S+)$", text, re.M)
        updated = re.search(r"^Updated at: \S+", text, re.M)
        url = url_line.group(1) if url_line else ""
        try:
            parsed = urlsplit(url)
        except ValueError:
            raise FileSearchError("Markdown Article URL is malformed") from None
        if (not text.startswith("# ") or not id_line or int(id_line.group(1)) != article_id
                or not updated or parsed.scheme != "https" or parsed.netloc != "support.optisigns.com"
                or not re.fullmatch(rf"/hc/[a-z0-9-]+/articles/{article_id}(?:-[^/]+)?/?", parsed.path)):
            raise FileSearchError("Markdown is missing matching Article ID, URL, title or timestamp metadata")
        files.append(IngestionFile(article_id, title, candidate, digest, url))
        seen_ids.add(article_id)
        seen_hashes.add(digest)
    return files


def save_report(path: Path, report: dict):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def ingest_manifest(client, store_name: str, manifest_path: Path, state_path: Path, report_path: Path,
                    *, expected_count=30, timeout_seconds=180) -> dict:
    """Caller holds the shared lock. Existing Store only; no delete/replace calls."""
    if not re.fullmatch(r"fileSearchStores/[A-Za-z0-9_-]+", store_name or ""):
        raise FileSearchError("A configured GEMINI_FILE_SEARCH_STORE_NAME is required; no Store will be created")
    if timeout_seconds <= 0:
        raise FileSearchError("Indexing timeout must be positive")
    files = load_manifest(manifest_path, expected_count=expected_count)
    store = client.file_search_stores.get(name=store_name)
    if store.embedding_model != EMBEDDING_MODEL:
        raise FileSearchError("Configured Store uses an incompatible embedding model; no replacement will be created")
    report = {
        "store_name": store_name, "source_manifest": str(Path(manifest_path).resolve()),
        "total_input": len(files), "active": 0, "uploaded_new": 0, "skipped": 0, "failed": 0,
        "pending": len(files), "files": [
            {"id": item.id, "title": item.title, "article_url": item.article_url,
             "sha256": item.sha256, "display_name": item.display_name,
             "path": str(item.path), "status": "pending"} for item in files
        ],
        "youtube_mentions": [
            {"id": item.id, "title": item.title} for item in files
            if "youtube" in item.path.read_text(encoding="utf-8").casefold()
        ],
        "youtube_coverage": "Mentions alone do not establish coverage; review source instructions before claiming support.",
    }
    def persist_report():
        report['ingestion_metrics'] = file_metrics(
            report['total_input'], report['active'], report['uploaded_new'], report['skipped'], report['failed'])
        save_report(report_path, report)
        log_metrics(LOGGER, report['ingestion_metrics'])

    LOGGER.info("Existing Store ID: %s; input files=%d", store_name, len(files))
    persist_report()
    for item, record in zip(files, report["files"]):
        record["status"] = "indexing"
        persist_report()
        try:
            if hashlib.sha256(item.path.read_bytes()).hexdigest() != item.sha256:
                raise FileSearchError("Markdown changed after preflight; refusing to upload")
            result = upload_markdown(client, store_name, item.path, state_path, timeout_seconds=timeout_seconds)
            record.update(status="ACTIVE", document_name=result.document_name,
                          disposition="uploaded_new" if result.uploaded else "skipped")
            report["active"] += 1
            report[record["disposition"]] += 1
        except Exception as error:
            code = error.code if isinstance(error, errors.APIError) and isinstance(error.code, int) else None
            record.update(status="failed", error_code=code,
                          error="Upload/indexing unconfirmed; operation state retained. No raw exception logged.")
            report["failed"] += 1
            LOGGER.error("Article %d upload/indexing unconfirmed; HTTP=%s", item.id, code)
            if code in {401, 403, 429}:
                report["halt_reason"] = "Authentication/access/quota rejected the request; remaining files are pending."
        report["pending"] -= 1
        persist_report()
        LOGGER.info("Progress: ACTIVE=%d, new=%d, skipped=%d, failed=%d, pending=%d",
                    report["active"], report["uploaded_new"], report["skipped"], report["failed"], report["pending"])
        if "halt_reason" in report:
            break
    return report
