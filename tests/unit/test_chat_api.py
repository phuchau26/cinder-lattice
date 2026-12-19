"""HTTP adapter tests: no network, credentials, or production catalog required."""

import socket
import sys
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from src.assistant.service import AssistantReply, REFUSAL
from src.web import app as web

URL = 'https://support.optisigns.com/hc/en-us/articles/360051014713-YouTube'
_INTERNAL_CONNECT = socket.socket.connect


@pytest.fixture(autouse=True)
def windows_event_loop_pipe(isolate_tests, monkeypatch):
    # Windows asyncio implements its internal wakeup pipe with loopback sockets.
    # Permit only this explicitly constructed pair; global HTTP/network guards stay in place.
    if sys.platform == 'win32':
        def internal_pair():
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                listener.listen(1)
                sender = socket.socket()
                try:
                    _INTERNAL_CONNECT(sender, listener.getsockname())
                    receiver, _ = listener.accept()
                    return receiver, sender
                except BaseException:
                    sender.close()
                    raise
        monkeypatch.setattr(socket, 'socketpair', internal_pair)


def reply(answer='Use the YouTube app.', urls=None):
    return AssistantReply(answer, [URL] if urls is None else urls, [], [], 'not exposed')


def test_chat_returns_only_answer_and_validated_titles():
    answerer = MagicMock(return_value=(reply(urls=[URL, URL]), {URL: 'YouTube guide'}))
    with TestClient(web.create_app(answerer)) as client:
        response = client.post('/api/chat', json={'message': '  How do I add YouTube?  '})
        assert response.status_code == 200
        assert response.json() == {'answer': 'Use the YouTube app.', 'citations': [{'title': 'YouTube guide', 'url': URL}]}
        assert client.get('/api/health').json() == {'status': 'ok'}
    answerer.assert_called_once_with('How do I add YouTube?')


@pytest.mark.parametrize('body', [{}, {'message': ''}, {'message': '  '}, {'message': 'x' * 4001},
                                  {'message': 'Hi', 'api_key': 'not-a-key'}, {'message': 3}])
def test_invalid_input_does_not_call_assistant(body):
    answerer = MagicMock()
    with TestClient(web.create_app(answerer)) as client:
        assert client.post('/api/chat', json=body).status_code == 422
    answerer.assert_not_called()


def test_existing_refusal_is_preserved_without_sources():
    with TestClient(web.create_app(lambda question: (reply(REFUSAL, []), {}))) as client:
        assert client.post('/api/chat', json={'message': 'Bake a cake'}).json() == {'answer': REFUSAL, 'citations': []}


@pytest.mark.parametrize('code,status', [(429, 429), (403, 503), (None, 503)])
def test_errors_never_expose_provider_details(code, status):
    error = RuntimeError('private provider detail / bearer value')
    error.code = code
    answerer = MagicMock(side_effect=error)
    with TestClient(web.create_app(answerer)) as client:
        response = client.post('/api/chat', json={'message': 'Hello'})
        assert response.status_code == status
        assert 'private' not in response.text and 'bearer' not in response.text


def test_unknown_source_fails_closed():
    with TestClient(web.create_app(lambda q: (reply(), {}))) as client:
        assert client.post('/api/chat', json={'message': 'Hello'}).status_code == 503


def test_adapter_reuses_assistant_and_reloads_catalog(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'load_dotenv', lambda path: None)
    monkeypatch.setenv('API_KEY', 'test-only-value')
    monkeypatch.setenv('GEMINI_FILE_SEARCH_STORE_NAME', 'fileSearchStores/test')
    monkeypatch.setenv('OPTIBOT_CHAT_CATALOGS', str(tmp_path / 'catalog.json'))
    catalog = {'files': [{'article_url': URL, 'title': 'YouTube guide'}]}
    loader = MagicMock(return_value=catalog)
    sdk = MagicMock()
    monkeypatch.setattr(web, 'load_catalog', loader)
    monkeypatch.setattr(web.genai, 'Client', sdk)
    assistant = MagicMock(return_value=reply())
    monkeypatch.setattr(web, 'ask_assistant', assistant)
    answerer = web.configured_answerer()
    sdk.assert_not_called()  # No live request on application startup.
    answerer('YouTube?')
    assistant.assert_called_once_with(sdk.return_value.__enter__.return_value, catalog, 'YouTube?')
    assert loader.call_count == 2


def test_built_frontend_is_served_without_shadowing_api(tmp_path):
    (tmp_path / 'index.html').write_text('<h1>OptiBot</h1>')
    with TestClient(web.create_app(lambda q: (reply(), {URL: None}), static_dir=tmp_path)) as client:
        assert '<h1>OptiBot</h1>' in client.get('/').text
        assert client.post('/api/chat', json={'message': 'Hello'}).status_code == 200


def test_rate_limit_returns_retry_after_before_calling_assistant(monkeypatch):
    monkeypatch.setenv('CHAT_RATE_LIMIT', '1')
    answerer = MagicMock(return_value=(reply(), {URL: 'Guide'}))
    with TestClient(web.create_app(answerer)) as client:
        assert client.post('/api/chat', json={'message':'Help'}).status_code == 200
        response = client.post('/api/chat', json={'message':'Help'}, headers={'X-Forwarded-For':'8.8.8.8'})
        assert response.status_code == 429
        assert 1 <= int(response.headers['Retry-After']) <= 60
        assert client.get('/api/health').status_code == 200
    answerer.assert_called_once()


def test_catalog_atomic_refresh_is_visible_without_server_restart(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(web, 'load_dotenv', lambda path: None)
    monkeypatch.setenv('GEMINI_API_KEY','test-only-placeholder')
    monkeypatch.setenv('GEMINI_FILE_SEARCH_STORE_NAME','fileSearchStores/test')
    path=tmp_path/'catalog.json'
    monkeypatch.setenv('OPTIBOT_CHAT_CATALOGS',str(path))
    def write(article_id):
        url=f'https://support.optisigns.com/hc/en-us/articles/{article_id}-Guide'
        row={'id':article_id,'title':'Guide','status':'ACTIVE','sha256':'a'*64,
             'display_name':'optibot-sha256-'+'a'*64+'.md',
             'document_name':'fileSearchStores/test/documents/doc','article_url':url}
        temporary=tmp_path/'incoming.json'
        temporary.write_text(json.dumps({'store_name':'fileSearchStores/test','files':[row]}))
        temporary.replace(path)
        return url
    first=write(123)
    monkeypatch.setattr(web.genai,'Client',MagicMock())
    monkeypatch.setattr(web,'ask_assistant',lambda client,catalog,q: reply(urls=[catalog['files'][0]['article_url']]))
    answerer=web.configured_answerer()
    assert first in answerer('Help')[1]
    second=write(456)
    assert second in answerer('Help')[1] and first not in answerer('Help')[1]
