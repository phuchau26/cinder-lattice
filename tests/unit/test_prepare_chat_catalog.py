"""Read-only checkpoint export: validates identities before atomic local replacement."""

import hashlib
import json
from unittest.mock import MagicMock

import pytest

from scripts import prepare_chat_catalog as prep
from src.knowledge_base import FileSearchError

STORE = 'fileSearchStores/test'


def checkpoint():
    return {'sync': {'store_name': STORE, 'articles': {
        '123': {'active': {'sha256': 'a' * 64, 'document_name': STORE + '/documents/abc',
                           'title': 'Example', 'article_url': 'https://support.optisigns.com/hc/en-us/articles/123-Example'}},
        '456': {'pending': {'operation_name': 'operations/not-yet-ready'}},
    }}}


def setup_api(monkeypatch, snapshot, checksum=None):
    body = json.dumps(snapshot).encode()
    asset = {'id': 20, 'state': 'uploaded', 'name': f'checkpoint-123-{checksum or hashlib.sha256(body).hexdigest()}.json'}
    api = MagicMock(side_effect=[{'id': 1}, [asset, {'id': 21, 'name': 'writer-lock.json'}]])
    monkeypatch.setattr(prep, 'gh_json', api)
    download = MagicMock(return_value=body)
    monkeypatch.setattr(prep.subprocess, 'check_output', download)
    return api, download


def test_exports_active_identities_with_get_only_and_no_pending(monkeypatch, tmp_path):
    api, download = setup_api(monkeypatch, checkpoint())
    output = tmp_path / 'catalog.json'
    assert prep.prepare_catalog('owner/repo', output, STORE) == (1, 20)
    catalog = json.loads(output.read_text())
    assert [r['id'] for r in catalog['files']] == [123]
    assert catalog['files'][0]['display_name'] == 'optibot-sha256-' + 'a' * 64 + '.md'
    args = download.call_args.args[0]
    assert args == ['gh', 'api', 'repos/owner/repo/releases/assets/20', '-H', 'Accept: application/octet-stream']
    assert not list(tmp_path.glob('*.tmp'))
    assert api.call_count == 2


@pytest.mark.parametrize('failure', ['checksum', 'store', 'url', 'download', 'replace'])
def test_failure_preserves_existing_local_catalog(monkeypatch, tmp_path, failure):
    snapshot = checkpoint()
    if failure == 'store':
        snapshot['sync']['store_name'] = 'fileSearchStores/other'
    if failure == 'url':
        snapshot['sync']['articles']['123']['active']['article_url'] = 'https://evil.example/123'
    _, download = setup_api(monkeypatch, snapshot, '0' * 64 if failure == 'checksum' else None)
    if failure == 'download':
        download.side_effect = TimeoutError('test')
    if failure == 'replace':
        monkeypatch.setattr(prep.Path, 'replace', MagicMock(side_effect=OSError('interrupted')))
    output = tmp_path / 'catalog.json'
    output.write_text('previous catalog')
    with pytest.raises((FileSearchError, OSError, TimeoutError)):
        prep.prepare_catalog('owner/repo', output, STORE)
    assert output.read_text() == 'previous catalog'
    assert not list(tmp_path.glob('*.tmp'))


def test_gh_json_does_not_request_mutation(monkeypatch):
    call = MagicMock(return_value=b'{"id":1}')
    monkeypatch.setattr(prep.subprocess, 'check_output', call)
    assert prep.gh_json('repos/owner/repo') == {'id': 1}
    assert call.call_args.args[0] == ['gh', 'api', 'repos/owner/repo']


def test_refresh_replaces_old_catalog_with_new_active_identity(monkeypatch, tmp_path):
    output=tmp_path/'catalog.json'
    setup_api(monkeypatch,checkpoint())
    prep.prepare_catalog('owner/repo',output,STORE)
    snapshot=checkpoint()
    snapshot['sync']['articles']['123']['active']['document_name']=STORE+'/documents/newversion'
    snapshot['sync']['articles']['123']['active']['sha256']='b'*64
    setup_api(monkeypatch,snapshot)
    prep.prepare_catalog('owner/repo',output,STORE)
    catalog=json.loads(output.read_text())
    assert catalog['files'][0]['document_name'].endswith('/newversion')
    assert catalog['generated_at']
    import os
    if os.name != 'nt':
        assert output.stat().st_mode & 0o777 == 0o644
