"""Offline HTTP/container smoke; never constructs a Gemini client."""
from pathlib import Path
from types import SimpleNamespace
import os
from fastapi.testclient import TestClient
from src.web.app import create_app

URL = 'https://support.optisigns.com/hc/en-us/articles/123-Smoke'
reply = SimpleNamespace(answer='Offline smoke only.', article_urls=[URL])
with TestClient(create_app(lambda q: (reply, {URL: 'Offline fixture'}))) as client:
    assert client.get('/').status_code == 200
    assert client.get('/api/health').json() == {'status': 'ok'}
    assert client.post('/api/chat', json={'message': ''}).status_code == 422
    result = client.post('/api/chat', json={'message': 'Offline smoke'})
    assert result.status_code == 200 and result.json()['citations'][0]['url'] == URL
    assert client.get('/.env').status_code == 404
assert os.getuid() == 10001
assert not Path('/app/.env').exists()
assert not Path('/app/frontend/node_modules').exists()
assert not Path('/app/.git').exists()
assert not Path('/app/data/daily').exists()
assert not Path('/usr/local/bin/node').exists()
print('PASS: static UI, health, mocked chat/citations, validation, non-root, image exclusions')
