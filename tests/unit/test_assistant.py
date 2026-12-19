"""Offline prompt, source identity, formatting, and CLI checks."""

import json
import re
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock

import pytest

from scripts import ask_assistant as cli
from src.assistant.config import SYSTEM_PROMPT
from src.assistant.service import AssistantReply, REFUSAL, ask_assistant, format_issues, load_catalog
from src.knowledge_base import FileSearchError
from src.knowledge_base.query import Citation, QueryResult, query_store

STORE = 'fileSearchStores/unit-store'
URL = 'https://support.optisigns.com/hc/en-us/articles/123-YouTube'


def record(article_id=123):
    return {'id': article_id, 'article_url': URL.replace('123', str(article_id)),
            'sha256': f'{article_id:064x}', 'display_name': f'optibot-sha256-{article_id:064x}.md',
            'document_name': STORE + f'/documents/doc-{article_id}', 'status': 'ACTIVE'}


def write_catalog(tmp_path, files=None, store=STORE):
    path = tmp_path / 'catalog.json'
    path.write_text(json.dumps({'store_name': store, 'files': files if files is not None else [record()]}))
    return path


def mock_query(monkeypatch, answer, ids=(123,)):
    citations = [Citation(record(i)['display_name'], 'Retrieved excerpt') for i in ids]
    query = MagicMock(return_value=QueryResult(answer, citations))
    monkeypatch.setattr('src.assistant.service.query_store', query)
    return query


def test_exact_prompt_and_interactions_system_instruction(client):
    assert SYSTEM_PROMPT == ('You are OptiBot, the customer-support bot for OptiSigns.com.\n\n'
        '• Tone: helpful, factual, concise.\n• Only answer using the uploaded docs.\n'
        '• Max 5 bullet points; else link to the doc.\n'
        '• Cite up to 3 "Article URL:" lines per reply.')
    client.interactions.create.return_value = Obj(output_text='Answer', steps=[])
    query_store(client, STORE, 'YouTube?', system_instruction=SYSTEM_PROMPT)
    assert client.interactions.create.call_args.kwargs['system_instruction'] == SYSTEM_PROMPT
    assert client.interactions.create.call_args.kwargs['tools'] == [
        {'type': 'file_search', 'file_search_store_names': [STORE]}]


def test_resolves_citations_adds_canonical_url_and_preserves_answer(monkeypatch):
    query = mock_query(monkeypatch, '- Open Files/Assets > Apps > YouTube.')
    catalog = {'store_name': STORE, 'files': [record()]}
    reply = ask_assistant(None, catalog, ' How do I add a YouTube video? ')
    assert reply.answer.endswith('Article URL: ' + URL)
    assert reply.article_urls == [URL]
    assert reply.model_issues == []
    query.assert_called_once_with(None, STORE, 'How do I add a YouTube video?', system_instruction=SYSTEM_PROMPT)


@pytest.mark.parametrize('ids', [(), (999,)])
def test_missing_or_unknown_sources_refuse_even_if_model_answers(monkeypatch, ids):
    mock_query(monkeypatch, 'Unsupported answer', ids)
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Outside question')
    assert reply.answer == REFUSAL
    assert reply.article_urls == []
    assert reply.model_issues


def test_deduplicates_sources_and_caps_at_three(monkeypatch):
    mock_query(monkeypatch, 'Read the documentation.', (123, 124, 125, 126, 123))
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record(i) for i in range(123, 127)]}, 'Help')
    assert len(reply.article_urls) == 3
    assert reply.answer.count('Article URL:') == 3
    assert not format_issues(reply.answer, reply.article_urls)
    assert len(reply.citations) == 5


@pytest.mark.parametrize('answer', [
    'Article URL: https://evil.example/doc',
    'Article URL: ' + URL + '\nArticle URL: ' + URL,
    'Article URL: [link](' + URL + ')',
    'Some text Article URL: ' + URL,
])
def test_invalid_model_format_uses_link_fallback(monkeypatch, answer):
    mock_query(monkeypatch, answer)
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Help')
    assert reply.model_issues
    assert reply.answer == 'Please see the documentation for details.\n\nArticle URL: ' + URL
    assert reply.raw_answer == answer


def test_valid_model_source_line_not_duplicated(monkeypatch):
    mock_query(monkeypatch, '- Paste URL.\n\nArticle URL: ' + URL)
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Help')
    assert reply.answer.count('Article URL:') == 1
    assert not reply.model_issues


@pytest.mark.parametrize('marker', ['*', '-', 'numbered'])
def test_overflow_flat_steps_preserve_every_instruction(monkeypatch, marker):
    steps = [f'{i}.' if marker == 'numbered' else marker for i in range(1, 8)]
    raw = 'Instructions:\n\n' + '\n'.join(f'{mark} Action {i}.' for i, mark in enumerate(steps, 1))
    mock_query(monkeypatch, raw)
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Help')
    assert reply.raw_answer == raw
    assert not reply.model_issues
    assert len(re.findall(r'^- ', reply.answer, re.M)) == 5
    for i in range(1, 8):
        assert f'Action {i}.' in reply.answer
    assert reply.article_urls == [URL]


def test_compaction_does_not_rewrite_code_or_nested_lists():
    from src.assistant.service import compact_flat_steps
    for raw in ['- Top\n  - Nested\n' * 6, '```\n' + '- Code\n' * 6 + '```']:
        assert compact_flat_steps(raw) == raw


def test_verified_markdown_source_label_preserves_instructions(monkeypatch):
    raw = '- Do the documented action.\n\nDetails: [Article URL: ' + URL + '](' + URL + ')'
    mock_query(monkeypatch, raw)
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Help')
    assert '- Do the documented action.' in reply.answer
    assert not reply.model_issues
    assert reply.answer.count('Article URL:') == 1
    assert reply.raw_answer == raw


def test_mismatched_markdown_source_label_still_fails_closed(monkeypatch):
    mock_query(monkeypatch, '- Action.\n[Article URL: ' + URL + '](https://evil.example/doc)')
    reply = ask_assistant(None, {'store_name': STORE, 'files': [record()]}, 'Help')
    assert reply.model_issues
    assert 'evil.example' not in reply.answer


def test_code_lines_not_counted_as_bullets():
    assert not format_issues('```text\n' + '- code\n' * 6 + '```', [])


def test_empty_question_rejected_before_api(client):
    with pytest.raises(FileSearchError):
        ask_assistant(client, {}, ' ')
    client.interactions.create.assert_not_called()


def test_catalog_load_merge_and_pending_filter(tmp_path):
    a, b = record(), record(124)
    b['status'] = 'pending'
    path = write_catalog(tmp_path, [a, b])
    assert load_catalog([path, path], STORE)['files'] == [a]


@pytest.mark.parametrize('change', [
    {'article_url': 'https://evil.example/hc/en-us/articles/123-YouTube'},
    {'article_url': URL + '?redirect=evil'}, {'article_url': URL.replace('/123-', '/999-')},
    {'sha256': 'bad'}, {'display_name': 'fixture.md'},
    {'document_name': 'fileSearchStores/other/documents/doc'}, {'status': 'pending'},
])
def test_catalog_rejects_bad_metadata_or_empty_active_set(tmp_path, change):
    a = record(); a.update(change)
    with pytest.raises(FileSearchError):
        load_catalog([write_catalog(tmp_path, [a])], STORE)


def test_catalog_wrong_store_and_conflicts(tmp_path):
    with pytest.raises(FileSearchError):
        load_catalog([write_catalog(tmp_path)], 'fileSearchStores/other')
    a, b = record(), record(); b['article_url'] = URL + '-Conflict'
    with pytest.raises(FileSearchError):
        load_catalog([write_catalog(tmp_path, [a, b])], STORE)


def test_catalog_missing_or_invalid_file(tmp_path):
    with pytest.raises(FileSearchError):
        load_catalog([tmp_path / 'missing.json'], STORE)
    path = tmp_path / 'invalid.json'; path.write_text('null')
    with pytest.raises(FileSearchError):
        load_catalog([path], STORE)


def test_cli_show_prompt_is_offline(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['ask', '--show-prompt'])
    assert cli.main() == 0
    assert capsys.readouterr().out.strip() == SYSTEM_PROMPT


def test_cli_missing_key_does_not_read_catalog(monkeypatch, capsys):
    monkeypatch.setattr(cli, 'load_dotenv', lambda *_: None)
    monkeypatch.setattr('sys.argv', ['ask', '--question', 'Help', '--catalog', 'missing'])
    assert cli.main() == 1
    assert 'GEMINI_API_KEY' in capsys.readouterr().err


def test_cli_suppresses_raw_exception_secrets(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli, 'load_dotenv', lambda *_: None)
    monkeypatch.setenv('GEMINI_API_KEY', 'unit-secret')
    monkeypatch.setenv('GEMINI_FILE_SEARCH_STORE_NAME', STORE)
    monkeypatch.setattr('sys.argv', ['ask', '--question', 'Help', '--catalog', str(write_catalog(tmp_path))])
    monkeypatch.setattr(cli.genai, 'Client', MagicMock(side_effect=RuntimeError('unit-secret')))
    assert cli.main() == 1
    assert 'unit-secret' not in capsys.readouterr().err


@pytest.mark.parametrize('diagnostics', [False, True])
def test_cli_displays_validated_reply_and_redacts_key(monkeypatch, capsys, tmp_path, diagnostics):
    monkeypatch.setattr(cli, 'load_dotenv', lambda *_: None)
    monkeypatch.setenv('GEMINI_API_KEY', 'unit-secret')
    monkeypatch.setenv('GEMINI_FILE_SEARCH_STORE_NAME', STORE)
    args = ['ask', '--question', 'Help', '--catalog', str(write_catalog(tmp_path))]
    monkeypatch.setattr('sys.argv', args + (['--json'] if diagnostics else []))
    monkeypatch.setattr(cli.genai, 'Client', MagicMock())
    monkeypatch.setattr(cli, 'ask_assistant', lambda *_: AssistantReply('Safe reply', [], [], [], 'unit-secret'))
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert 'Safe reply' in output and 'unit-secret' not in output
    if diagnostics:
        assert json.loads(output)['raw_answer'] == '[REDACTED]'
    else:
        assert output.strip() == 'Safe reply'
