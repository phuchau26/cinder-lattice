"""Offline CLI exit status and manifest output using temporary datasets."""

import json
import sys

from scripts import clean_articles


def test_cli_processes_existing_dataset_without_network(dataset, record, tmp_path, monkeypatch, capsys):
    source = dataset([record(1), record(2)])
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["clean_articles", "--input-dir", str(source), "--output-dir", str(output)])

    assert clean_articles.main() == 0

    report = json.loads(capsys.readouterr().out)
    assert (report["total_input"], report["successful"], report["failed"]) == (2, 2, 0)
    assert len(list(output.glob("*.md"))) == 2


def test_cli_returns_failure_for_partial_batch(dataset, record, tmp_path, monkeypatch, capsys):
    source = dataset([record(1, html="<script>noise</script>")])
    monkeypatch.setattr(sys, "argv", ["clean_articles", "--input-dir", str(source), "--output-dir", str(tmp_path / "output")])

    assert clean_articles.main() == 1

    report = json.loads(capsys.readouterr().out)
    assert report["failed"] == 1 and report["created"] == 0


def test_cli_reports_missing_manifest_without_output(tmp_path, monkeypatch, capsys):
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["clean_articles", "--input-dir", str(tmp_path / "missing"), "--output-dir", str(output)])

    assert clean_articles.main() == 1

    assert "Cleaner failed" in capsys.readouterr().err
    assert not output.exists()
