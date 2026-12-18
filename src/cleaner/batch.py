"""Manifest-driven offline conversion, preserving previous outputs and raw data."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from . import CleaningError
from .converter import article_filename, article_from_record, render_article


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CleaningError("Cannot read valid JSON from the input file") from None


def _store_markdown(output_dir: Path, article, text: str):
    existing = list(output_dir.glob(f"{article.id}-*.md"))
    if len(existing) > 1:
        raise CleaningError("Multiple existing Markdown files for this Article ID; review before retrying")
    path = existing[0] if existing else output_dir / article_filename(article)
    if path.is_symlink():
        raise CleaningError("Refusing a symlink as Markdown output")
    if path.exists():
        if path.read_bytes() != text.encode("utf-8"):
            raise CleaningError("Existing Markdown differs; preserving it instead of overwriting or duplicating")
        return path, "reused"
    # Exclusive creation prevents overwriting a file created by another run.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return path, "created"


def process_batch(input_dir: Path, output_dir: Path) -> dict:
    source, output = Path(input_dir).resolve(), Path(output_dir).resolve()
    if source == output or source in output.parents or output in source.parents:
        raise CleaningError("Input and output directories must be separate non-overlapping trees")
    manifest_path = source / "manifest.json"
    manifest = _read_json(manifest_path)
    entries = manifest.get("articles") if isinstance(manifest, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CleaningError("Input manifest must contain a nonempty articles list")
    if manifest.get("fetched") != len(entries):
        raise CleaningError("Manifest fetched count does not match its article entries")
    output.mkdir(parents=True, exist_ok=True)
    report = {
        "source_manifest": str(manifest_path), "created_at": datetime.now(timezone.utc).isoformat(),
        "total_input": len(entries), "successful": 0, "failed": 0, "created": 0, "reused": 0,
        "articles": [],
    }
    seen = set()
    for entry in entries:
        result = {"id": entry.get("id") if isinstance(entry, dict) else None,
                  "title": entry.get("title") if isinstance(entry, dict) else None, "output_path": None}
        try:
            article_id = result["id"]
            if type(article_id) is not int or article_id <= 0 or article_id in seen:
                raise CleaningError("Manifest Article IDs must be positive and unique")
            seen.add(article_id)
            # The crawler manifest enumerates IDs; its normalized files live here.
            path = source / "articles" / f"{article_id}.json"
            if not path.resolve().is_relative_to(source / "articles"):
                raise CleaningError("Article input resolves outside the dataset articles directory")
            record = _read_json(path)
            article = article_from_record(record)
            if article.id != article_id or article.title != result["title"]:
                raise CleaningError("Article metadata does not match the input manifest entry")
            text = render_article(record)
            destination, status = _store_markdown(output, article, text)
            result.update(status=status, output_path=str(destination), sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
            report["successful"] += 1
            report[status] += 1
        except (CleaningError, OSError) as error:
            result.update(status="failed", error=str(error) if isinstance(error, CleaningError) else "Cannot write Markdown output; existing files were preserved")
            report["failed"] += 1
        report["articles"].append(result)
    # Immutable per-run reports preserve the audit trail; repeated runs reuse MD.
    reports_dir = output / "manifests"
    reports_dir.mkdir(exist_ok=True)
    destination = reports_dir / f"manifest-{uuid4().hex}.json"
    report["manifest_path"] = str(destination)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report
