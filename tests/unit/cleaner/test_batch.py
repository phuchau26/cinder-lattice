"""Batch manifests, reruns, conflicts, and partial failures without data loss."""

import hashlib
import json
from pathlib import Path

import pytest

from src.cleaner import CleaningError
from src.cleaner.batch import process_batch


def test_batch_creates_one_file_per_manifest_article_and_accurate_report(dataset, record, tmp_path):
    source = dataset([record(1), record(2)])
    # A stray input file must not be processed unless the manifest lists it.
    (source / "articles/999.json").write_text(json.dumps(record(999)), encoding="utf-8")
    before = {path: path.read_bytes() for path in source.rglob("*.json")}

    report = process_batch(source, tmp_path / "output")

    assert (report["total_input"], report["successful"], report["failed"], report["created"]) == (2, 2, 0, 2)
    assert len(list((tmp_path / "output").glob("*.md"))) == 2
    for entry in report["articles"]:
        path = Path(entry["output_path"])
        assert path.is_file() and path.name.startswith(f"{entry['id']}-")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    assert json.loads(Path(report["manifest_path"]).read_text(encoding="utf-8")) == report
    assert all(path.read_bytes() == content for path, content in before.items())


def test_rerun_reuses_identical_files_and_preserves_previous_report(dataset, record, tmp_path):
    source, output = dataset([record(1), record(2)]), tmp_path / "output"
    first = process_batch(source, output)
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in output.rglob("*") if path.is_file()}

    second = process_batch(source, output)

    assert (second["successful"], second["created"], second["reused"]) == (2, 0, 2)
    assert len(list(output.glob("*.md"))) == 2
    assert first["manifest_path"] != second["manifest_path"]
    assert all((path.read_bytes(), path.stat().st_mtime_ns) == state for path, state in before.items())


def test_conflicting_output_is_preserved_without_creating_duplicate(dataset, record, tmp_path):
    source, output = dataset([record(1)]), tmp_path / "output"
    process_batch(source, output)
    path, = output.glob("*.md")
    path.write_text("Manually edited content", encoding="utf-8")

    report = process_batch(source, output)

    assert (report["successful"], report["failed"]) == (0, 1)
    assert path.read_text(encoding="utf-8") == "Manually edited content"
    assert len(list(output.glob("*.md"))) == 1
    assert "preserving" in report["articles"][0]["error"]


def test_title_change_does_not_create_another_file_for_same_id(dataset, record, tmp_path):
    source, output = dataset([record(1)]), tmp_path / "output"
    process_batch(source, output)
    dataset([record(1, title="A changed title")])

    report = process_batch(source, output)

    assert report["failed"] == 1
    assert len(list(output.glob("*.md"))) == 1


def test_partial_failure_is_reported_and_other_articles_continue(dataset, record, tmp_path):
    source = dataset([record(1), record(2, html="<script>noise</script>"), record(3)])

    report = process_batch(source, tmp_path / "output")

    assert (report["total_input"], report["successful"], report["failed"]) == (3, 2, 1)
    assert [entry["status"] for entry in report["articles"]] == ["created", "failed", "created"]
    assert report["articles"][1]["output_path"] is None


def test_missing_input_file_is_a_failure_not_an_empty_markdown(dataset, record, tmp_path):
    source = dataset([record(1), record(2)])
    (source / "articles/1.json").unlink()

    report = process_batch(source, tmp_path / "output")

    assert (report["successful"], report["failed"]) == (1, 1)
    assert len(list((tmp_path / "output").glob("*.md"))) == 1


def test_duplicate_manifest_ids_are_rejected(dataset, record, tmp_path):
    source = dataset([record(1)], entries=[{"id": 1, "title": record(1)["title"]}] * 2)

    report = process_batch(source, tmp_path / "output")

    assert (report["successful"], report["failed"]) == (1, 1)
    assert len(list((tmp_path / "output").glob("*.md"))) == 1


def test_manifest_metadata_must_match_loaded_article(dataset, record, tmp_path):
    source = dataset([record(1)], entries=[{"id": 1, "title": "Wrong article title"}])

    report = process_batch(source, tmp_path / "output")

    assert report["failed"] == 1 and report["created"] == 0


@pytest.mark.parametrize("manifest", [{}, {"articles": []}, {"fetched": 2, "articles": [{"id": 1}]}])
def test_invalid_manifest_is_rejected_before_writing(tmp_path, manifest):
    source = tmp_path / "input"
    source.mkdir()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(CleaningError):
        process_batch(source, tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_input_output_overlap_is_rejected(dataset, record):
    source = dataset([record(1)])
    with pytest.raises(CleaningError, match="non-overlapping"):
        process_batch(source, source / "processed")


def test_corrupt_article_json_is_recorded_as_failed(dataset, record, tmp_path):
    source = dataset([record(1)])
    (source / "articles/1.json").write_text("not JSON", encoding="utf-8")

    report = process_batch(source, tmp_path / "output")

    assert report["failed"] == 1 and report["created"] == 0
