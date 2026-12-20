"""Offline integration of real discovery/fetch, Cleaner, uploader and state machine."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock

import pytest
from google.genai import types
import main as entry
from src.daily import pipeline
from src.daily.bootstrap import bootstrap
from src.daily.remote import CheckpointError
from src.daily.state import State, content_hash, initialize
from src.knowledge_base import uploader
from src.scraper.client import HelpCenterClient

STORE = 'fileSearchStores/unit-store'


class HTTPError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('unit-secret must never appear in reports')


def article(article_id=1, body='<h2>Setup</h2><p>Choose Files/Assets and YouTube.</p>'):
    return {'id': article_id, 'title': 'YouTube setup', 'html_url': f'https://support.optisigns.com/hc/en-us/articles/{article_id}-YouTube',
            'updated_at': '2026-12-18T00:00:00Z', 'body': body}


@pytest.fixture
def case(tmp_path, client, monkeypatch):
    rows = [article()]
    docs = {}
    session = MagicMock()
    def request(url, **kwargs):
        if url.endswith('/articles.json'):
            payload = {'articles': rows, 'next_page': None}
        else:
            article_id = int(url.rsplit('/', 1)[-1].split('.')[0])
            payload = {'article': next(a for a in rows if a['id'] == article_id)}
        return Obj(status_code=200, headers={'Content-Type': 'application/json'}, json=lambda: payload, close=lambda: None)
    session.get.side_effect = request
    http = HelpCenterClient(session=session, request_interval=0)
    def get(name):
        if name not in docs:
            raise HTTPError(404)
        return docs[name]
    def upload(**kwargs):
        digest = hashlib.sha256(Path(kwargs['file']).read_bytes()).hexdigest()
        name = STORE + '/documents/d-' + digest[:16]
        docs[name] = Obj(name=name, display_name=kwargs['config']['display_name'], state='STATE_ACTIVE', custom_metadata=[])
        return types.UploadToFileSearchStoreOperation(name=STORE+'/upload/operations/op', done=True, response={'document_name': name})
    client.file_search_stores.documents.list.side_effect = lambda **_: list(docs.values())
    client.file_search_stores.documents.get.side_effect = lambda **kw: get(kw['name'])
    client.file_search_stores.documents.delete.side_effect = lambda **kw: docs.pop(kw['name'], None)
    client.file_search_stores.upload_to_file_search_store.side_effect = upload
    initialize(tmp_path/'state', STORE)
    state = State(tmp_path/'state', STORE)
    result = Obj(rows=rows, docs=docs, client=client, http=http, state=state, root=tmp_path)
    result.run = lambda: pipeline.run_job(http, client, result.state, tmp_path/'reports')
    return result


def test_new_then_rerun_no_duplicate_real_modules(case):
    first = case.run()
    assert first['success'] and first['added'] == 1 and first['failed'] == 0
    report = case.run()
    assert report['skipped'] == 1 and report['success']
    assert report['total_discovered'] == 1
    assert report['duration_seconds'] >= 0 and report['execution_id'] and report['started_at']
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == 1
    assert len(case.docs) == 1
    restored = State(case.state.directory, STORE)
    assert restored.data == case.state.data


def test_update_active_before_old_delete_and_fixture_preserved(case):
    case.run()
    old = case.state.data['articles']['1']['active']['document_name']
    case.docs[STORE+'/documents/fixture'] = Obj(name=STORE+'/documents/fixture', display_name='fixture.md', state='STATE_ACTIVE', custom_metadata=[])
    case.rows[0]['body'] = '<p>Updated procedure: choose Apps then Save.</p>'
    def remove(**kwargs):
        pending = case.state.data['articles']['1']['pending']
        assert case.docs[pending['document_name']].state == 'STATE_ACTIVE'
        assert pending['document_name'] != old
        case.docs.pop(kwargs['name'])
    case.client.file_search_stores.documents.delete.side_effect = remove
    result = case.run()
    assert result['updated'] == 1 and result['success']
    assert old not in case.docs and STORE+'/documents/fixture' in case.docs
    assert case.run()['skipped'] == 1
    from src.assistant.service import load_catalog
    catalog = load_catalog([case.state.directory/'assistant-catalog.json'], STORE)
    assert catalog['files'][0]['document_name'] == case.state.data['articles']['1']['active']['document_name']


def test_timestamp_only_change_skips(case):
    case.run()
    case.rows[0]['updated_at'] = '2026-12-19T00:00:00Z'
    assert case.run()['skipped'] == 1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == 1


def test_indexing_failure_does_not_delete_or_promote(case):
    case.run()
    active = dict(case.state.data['articles']['1']['active'])
    case.rows[0]['body'] = '<p>New version.</p>'
    original = case.client.file_search_stores.upload_to_file_search_store.side_effect
    def failed(**kwargs):
        op = original(**kwargs)
        case.docs[op.response.document_name].state = 'STATE_FAILED'
        return op
    case.client.file_search_stores.upload_to_file_search_store.side_effect = failed
    report = case.run()
    assert not report['success'] and report['failed'] == 1
    assert case.state.data['articles']['1']['active'] == active
    assert case.state.data['articles']['1']['pending']
    case.client.file_search_stores.documents.delete.assert_not_called()
    assert 'unit-secret' not in json.dumps(report)


def test_upload_ambiguous_failure_is_not_retried_blindly(case):
    case.client.file_search_stores.upload_to_file_search_store.side_effect = HTTPError(503)
    assert case.run()['failed'] == 1
    assert case.run()['failed'] == 1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == 1
    assert not case.state.data['articles']['1'].get('active')


def test_cleanup_failure_resume_without_upload_and_404_idempotent(case):
    case.run()
    old = case.state.data['articles']['1']['active']['document_name']
    case.rows[0]['body'] = '<p>New procedure.</p>'
    case.client.file_search_stores.documents.delete.side_effect = HTTPError(403)
    report = case.run()
    assert report['failed'] == 1 and not report['success']
    assert case.state.data['articles']['1']['active']['document_name'] == old
    assert case.state.data['articles']['1']['pending']['phase'] == 'cleanup'
    calls = case.client.file_search_stores.upload_to_file_search_store.call_count
    # Simulate deletion succeeding remotely, followed by loss of its response.
    case.docs.pop(old)
    case.client.file_search_stores.documents.delete.side_effect = HTTPError(404)
    case.state = State(case.state.directory, STORE)
    result = case.run()
    assert result['success'] and result['resumed'] == 1 and result['updated'] == 1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == calls


def test_resume_rechecks_new_active_before_deletion(case):
    case.run()
    case.rows[0]['body'] = '<p>New content.</p>'
    case.client.file_search_stores.documents.delete.side_effect = HTTPError(403)
    case.run()
    pending = case.state.data['articles']['1']['pending']
    case.docs[pending['document_name']].state = 'STATE_PENDING'
    case.client.file_search_stores.documents.delete.reset_mock()
    assert case.run()['failed'] == 1
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_deletion_requires_observed_absence(case):
    case.run()
    case.rows[0]['body'] = '<p>Different content.</p>'
    case.client.file_search_stores.documents.delete.side_effect = lambda **_: None
    result = case.run()
    assert result['failed'] == 1
    assert case.state.data['articles']['1']['pending']['phase'] == 'cleanup'


def test_content_reversion_can_recreate_deleted_version(case):
    old_body = case.rows[0]['body']
    case.run(); case.rows[0]['body'] = '<p>Second.</p>'; assert case.run()['success']
    case.rows[0]['body'] = old_body
    assert case.run()['success'] and len(case.docs) == 1


def test_checkpoint_failure_prevents_upload(case, monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'unit-secret')
    remote = MagicMock()
    remote.save.side_effect = CheckpointError('unit-secret')
    case.state.remote = remote
    result = case.run()
    assert not result['success'] and result['failed'] == 1 and 'halt_reason' in result
    case.client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert 'unit-secret' not in json.dumps(result)


def test_submitting_marker_must_be_durable_before_upload(case):
    remote = MagicMock()
    remote.save.side_effect = CheckpointError('storage rejected')
    case.state.remote = remote
    assert case.run()['failed'] == 1
    case.client.file_search_stores.upload_to_file_search_store.assert_not_called()
    assert 'submitting' in case.state.upload_path.read_text()


def test_resume_after_submitting_checkpoint_before_response(case):
    case.client.file_search_stores.upload_to_file_search_store.side_effect = HTTPError(503)
    case.run()
    pending = case.state.data['articles']['1']['pending']
    name = STORE+'/documents/recovered'
    case.docs[name] = Obj(name=name, display_name='optibot-sha256-'+pending['sha256']+'.md', state='STATE_ACTIVE', custom_metadata=[])
    result = case.run()
    assert result['success'] and result['resumed'] == 1 and result['added'] == 1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == 1


def test_pending_operation_resume(case, monkeypatch):
    original = case.client.file_search_stores.upload_to_file_search_store.side_effect
    def pending(**kwargs):
        op = original(**kwargs)
        return types.UploadToFileSearchStoreOperation(name=op.name, done=False)
    case.client.file_search_stores.upload_to_file_search_store.side_effect = pending
    case.client.operations.get.side_effect = TimeoutError('unit-secret')
    monkeypatch.setattr(uploader.time, 'sleep', lambda *_: None)
    assert case.run()['failed'] == 1
    result = case.run()  # Server-side hash identity recovers ACTIVE without resubmit.
    assert result['success'] and result['resumed'] == 1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count == 1


def test_incomplete_discovery_fails_without_upload(case):
    case.http.session.get.side_effect = lambda *a, **k: Obj(status_code=200, headers={'Content-Type':'application/json'}, json=lambda:{'articles':case.rows,'next_page':'/api/v2/help_center/en-us/articles.json?page=2'}, close=lambda:None)
    result = pipeline.run_job(case.http, case.client, case.state, case.root/'reports', max_pages=1)
    assert not result['success'] and result['fatal_error']
    case.client.file_search_stores.upload_to_file_search_store.assert_not_called()


def test_fetch_missing_preserves_old(case):
    case.run()
    original = case.http.session.get.side_effect
    def missing(url, **kwargs):
        if url.endswith('/1.json'):
            return Obj(status_code=404, headers={}, close=lambda:None)
        return original(url, **kwargs)
    case.http.session.get.side_effect = missing
    result = case.run()
    assert result['failed'] == 1 and not result['success'] and len(case.docs) == 1
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_state_wrong_store_or_corruption_is_not_reset(case):
    with pytest.raises(Exception):State(case.state.directory, 'fileSearchStores/other')
    case.state.path.write_text('not json')
    with pytest.raises(Exception):State(case.state.directory, STORE)
    assert case.state.path.read_text() == 'not json'


def test_state_remote_roundtrip(case):
    case.run()
    remote = MagicMock()
    remote.load.return_value = {'sync':case.state.data,'uploads':json.loads(case.state.upload_path.read_text())}
    other = State(case.root/'new-runner', STORE, remote)
    assert other.data == case.state.data
    assert json.loads(other.upload_path.read_text()) == remote.load.return_value['uploads']


def test_retry_reads_only_transient():
    call = MagicMock(side_effect=[HTTPError(503), 'ok']); sleep=MagicMock()
    assert pipeline.retry_read(call,sleep=sleep)=='ok'
    assert call.call_count == 2
    with pytest.raises(HTTPError):pipeline.retry_read(MagicMock(side_effect=HTTPError(403)),sleep=sleep)


@pytest.mark.parametrize('alias', ['GEMINI_API_KEY','API_KEY'])
def test_main_alias_success_and_failure_exit_codes(case, monkeypatch, alias):
    monkeypatch.setattr(entry, 'load_dotenv', lambda *_: None)
    monkeypatch.setenv(alias,'unit-secret');monkeypatch.setenv('GEMINI_FILE_SEARCH_STORE_NAME',STORE)
    context = MagicMock();context.__enter__.return_value=case.client
    monkeypatch.setattr(entry.genai,'Client',MagicMock(return_value=context))
    monkeypatch.setattr(entry,'HelpCenterClient',lambda:case.http)
    args=['--state-dir',str(case.state.directory),'--report-dir',str(case.root/'reports')]
    assert entry.main(args)==0
    case.client.file_search_stores.documents.get.side_effect=HTTPError(403)
    assert entry.main(args)==1


def test_main_missing_config_reports_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(entry,'load_dotenv',lambda *_:None)
    assert entry.main(['--state-dir',str(tmp_path/'state'),'--report-dir',str(tmp_path/'reports')])==1
    report=json.loads(next((tmp_path/'reports').glob('*.json')).read_text())
    assert report['success'] is False and report['phase']=='startup'


def test_bootstrap_existing_state_refuses(case):
    with pytest.raises(Exception):bootstrap(case.state.directory,STORE,[])


def test_bootstrap_offline_validates_raw_md_and_catalog(tmp_path):
    from dataclasses import asdict
    from src.scraper.models import Article
    from src.cleaner.batch import process_batch
    raw = asdict(Article.from_api(article()))
    source = tmp_path/'raw';(source/'articles').mkdir(parents=True)
    (source/'articles/1.json').write_text(json.dumps(raw),encoding='utf-8')
    (source/'manifest.json').write_text(json.dumps({'fetched':1,'articles':[{'id':1,'title':raw['title']}]}))
    clean = process_batch(source,tmp_path/'processed')
    record = clean['articles'][0]
    catalog = {'store_name':STORE,'source_manifest':clean['manifest_path'],'files':[{
        'id':1,'status':'ACTIVE','article_url':raw['url'],'sha256':record['sha256'],
        'display_name':'optibot-sha256-'+record['sha256']+'.md','document_name':STORE+'/documents/known'}]}
    path=tmp_path/'ingestion.json';path.write_text(json.dumps(catalog))
    assert bootstrap(tmp_path/'adopted',STORE,[path])==1
    state=State(tmp_path/'adopted',STORE)
    assert state.data['articles']['1']['active']['content_hash']==content_hash(raw)
    raw['html_content']='<p>Changed after ingestion</p>'
    (source/'articles/1.json').write_text(json.dumps(raw))
    with pytest.raises(Exception):bootstrap(tmp_path/'other',STORE,[path])
    assert not (tmp_path/'other/sync.json').exists()


def test_pagination_dedup_and_new_discovery_not_fixed_list(case):
    page1=[article(101),article(102)];page2=[article(102),article(103)]
    all_rows={a['id']:a for a in page1+page2}
    def request(url,**kwargs):
        if 'page=2' in url:payload={'articles':page2,'next_page':None}
        elif url.endswith('/articles.json'):payload={'articles':page1,'next_page':'/api/v2/help_center/en-us/articles.json?page=2'}
        else:payload={'article':all_rows[int(url.rsplit('/',1)[-1].split('.')[0])]}
        return Obj(status_code=200,headers={'Content-Type':'application/json'},json=lambda:payload,close=lambda:None)
    case.http.session.get.side_effect=request
    result=case.run()
    assert result['success'] and result['total_discovered']==3 and result['added']==3
    assert result['duplicates_skipped']==1
    assert set(case.state.data['articles'])=={'101','102','103'}


def test_pending_catalog_withholds_both_versions(case):
    case.run();case.rows[0]['body']='<p>Updated article.</p>'
    case.client.file_search_stores.documents.delete.side_effect=HTTPError(403)
    case.run()
    catalog=json.loads((case.state.directory/'assistant-catalog.json').read_text())
    assert catalog['files']==[]


@pytest.mark.parametrize('code', [403, 429])
def test_exhausted_help_center_access_or_rate_limit_halts_batch(case, monkeypatch, code):
    from src.scraper import HelpCenterHTTPError, RateLimitError
    case.rows.append(article(2))
    failure = RateLimitError('retry budget exhausted') if code == 429 else HelpCenterHTTPError(code)
    fetch = MagicMock(side_effect=failure)
    monkeypatch.setattr(pipeline, 'fetch_article', fetch)
    report = case.run()
    assert report['total_discovered'] == 2 and report['failed'] == 1
    assert report['articles'][0]['error_code'] == code and report['halt_reason']
    assert fetch.call_count == 1 and not report['success']
    case.client.file_search_stores.upload_to_file_search_store.assert_not_called()



def test_production_shaped_checkpoint_resumes_all_399_without_reupload(case):
    from dataclasses import asdict
    from src.cleaner.converter import render_article
    from src.scraper.models import Article
    initial=[];uploads={}
    for article_id in range(1000,1198):
        row=article(article_id);raw=asdict(Article.from_api(row));markdown=render_article(raw)
        digest=hashlib.sha256(markdown.encode()).hexdigest();name=STORE+f'/documents/seed-{article_id}'
        version={'content_hash':content_hash(raw),'sha256':digest,'document_name':name,
                 'article_url':raw['url'],'title':raw['title'],'updated_at':raw['updated_at']}
        case.state.data['articles'][str(article_id)]={'active':version}
        case.docs[name]=Obj(name=name,state='STATE_ACTIVE',display_name='optibot-sha256-'+digest+'.md',custom_metadata=[])
        if article_id>=1042:uploads[STORE+':'+digest]={'status':'active','document_name':name}
        initial.append(row)
    pending_row=article(4414539282067);raw=asdict(Article.from_api(pending_row));markdown=render_article(raw)
    case.state.data['articles'][str(pending_row['id'])]={'pending':{
        'kind':'added','markdown':markdown,'content_hash':content_hash(raw),
        'sha256':hashlib.sha256(markdown.encode()).hexdigest(),
        'article_url':raw['url'],'title':raw['title'],'updated_at':raw['updated_at']}}
    remote=MagicMock();remote.load.return_value={'sync':case.state.data,'uploads':uploads}
    case.state=State(case.root/'fresh-runner',STORE,remote)
    # 156 added + 36 skipped + failed pending were reached in the first run;
    # the remaining 206 include six original articles plus 200 unseen articles.
    case.rows[:]=initial[42:]+initial[:36]+[pending_row]+initial[36:42]+[article(i) for i in range(2000,2200)]
    fixture=STORE+'/documents/fixture'
    case.docs[fixture]=Obj(name=fixture,state='STATE_ACTIVE',display_name='fixture.md',custom_metadata=[])
    result=case.run()
    assert result['success'] and result['total_discovered']==399
    assert result['skipped']==198 and result['added']==201 and result['resumed']==1 and result['failed']==0
    assert case.client.file_search_stores.upload_to_file_search_store.call_count==201
    old_displays={'optibot-sha256-'+key.split(':',1)[1]+'.md' for key in uploads}
    assert not any(c.kwargs['config']['display_name'] in old_displays for c in case.client.file_search_stores.upload_to_file_search_store.call_args_list)
    assert len(case.docs)==400 and fixture in case.docs
    assert not any(item.get('pending') for item in case.state.data['articles'].values())
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_resume_uses_stored_operation_when_document_not_listed(case,monkeypatch):
    original=case.client.file_search_stores.upload_to_file_search_store.side_effect
    completed=[]
    def submit(**kwargs):
        done=original(**kwargs);completed.append(done)
        return types.UploadToFileSearchStoreOperation(name=done.name,done=False)
    case.client.file_search_stores.upload_to_file_search_store.side_effect=submit
    case.client.operations.get.side_effect=TimeoutError('temporary operation read failure')
    monkeypatch.setattr(uploader.time,'sleep',lambda *_:None)
    assert case.run()['failed']==1
    assert any(v.get('operation') for v in json.loads(case.state.upload_path.read_text()).values())
    case.client.file_search_stores.documents.list.side_effect=lambda **_:[]
    case.client.operations.get.side_effect=lambda *_:completed[0]
    result=case.run()
    assert result['success'] and result['resumed']==1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count==1
    assert case.client.operations.get.call_count==2
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_failed_final_checkpoint_is_not_reported_success_and_resume_dedups(case):
    import copy
    accepted=[];calls=0
    remote=MagicMock()
    def save(envelope):
        nonlocal calls
        calls+=1
        if calls==3:raise CheckpointError('Unavailable',category='transient_http',status=503,original_type='HTTPError')
        accepted.append(copy.deepcopy(envelope))
    remote.save.side_effect=save;case.state.remote=remote
    report=case.run()
    assert report['failed']==1 and not report['success']
    assert report['articles'][0]['checkpoint_error']['http_status']==503
    assert report['articles'][0]['checkpoint_error']['original_exception_type']=='HTTPError'
    assert not accepted[-1]['sync']['articles']['1'].get('active')
    assert accepted[-1]['sync']['articles']['1']['pending']
    remote.load.return_value=accepted[-1]
    case.state=State(case.root/'recover',STORE,remote)
    result=case.run()
    assert result['success'] and result['resumed']==1
    assert case.client.file_search_stores.upload_to_file_search_store.call_count==1
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_daily_added_article_uses_only_three_critical_remote_checkpoints(case):
    remote=MagicMock();case.state.remote=remote
    assert case.run()['success']
    assert remote.save.call_count==3  # submitting, operation ID, final ACTIVE commit.
    before=remote.save.call_count
    assert case.run()['skipped']==1
    assert remote.save.call_count==before



def test_cleanup_rechecks_active_after_checkpoint_wait(case):
    case.run();case.rows[0]['body']='<p>Updated after original.</p>'
    remote=MagicMock()
    def checkpoint(envelope):
        pending=envelope['sync']['articles']['1'].get('pending',{})
        if pending.get('phase')=='cleanup':case.docs[pending['document_name']].state='STATE_FAILED'
    remote.save.side_effect=checkpoint;case.state.remote=remote
    result=case.run()
    assert not result['success'] and result['failed']==1
    case.client.file_search_stores.documents.delete.assert_not_called()



def test_lock_release_failure_marks_original_run_failed(case,monkeypatch):
    monkeypatch.setattr(entry,'load_dotenv',lambda *_:None)
    for key,value in {'GEMINI_API_KEY':'unit-key','GEMINI_FILE_SEARCH_STORE_NAME':STORE,
                      'DAILY_STATE_BACKEND':'github-release','GITHUB_REPOSITORY':'owner/repo','GITHUB_TOKEN':'unit-token'}.items():
        monkeypatch.setenv(key,value)
    remote=MagicMock();remote.__enter__.return_value=remote
    remote.load.return_value={'sync':case.state.data,'uploads':{}}
    def close_failure(*_):
        interim=json.loads(next((case.root/'reports').glob('*.json')).read_text())
        assert interim['success'] is False and interim['finalization_pending']
        raise CheckpointError('Forbidden',category='permanent_http',status=403)
    remote.__exit__.side_effect=close_failure
    monkeypatch.setattr(entry,'ReleaseCheckpoint',lambda *_,**__:remote)
    context=MagicMock();context.__enter__.return_value=case.client
    monkeypatch.setattr(entry.genai,'Client',MagicMock(return_value=context))
    monkeypatch.setattr(entry,'HelpCenterClient',lambda:case.http)
    args=['--state-dir',str(case.state.directory),'--report-dir',str(case.root/'reports')]
    assert entry.main(args)==1
    reports=list((case.root/'reports').glob('*.json'))
    assert len(reports)==1
    report=json.loads(reports[0].read_text())
    assert not report['success'] and report['phase']=='finalization' and report['added']==1
    assert report['checkpoint_error']['http_status']==403



def test_runtime_budget_defers_articles_without_mutation(case):
    import time
    report=pipeline.run_job(case.http,case.client,case.state,case.root/'reports',deadline=time.monotonic()+100)
    assert not report['success'] and report['deferred']==1
    assert report['failed']==0 and report['total_discovered']==1 and 'budget' in report['halt_reason'].lower()
    assert not case.state.data['articles']
    case.client.file_search_stores.upload_to_file_search_store.assert_not_called()
    case.client.file_search_stores.documents.delete.assert_not_called()


def test_daily_metrics_new_skipped_and_unavailable_chunks(case):
    first=case.run()
    m=first['ingestion_metrics']
    assert (m['total_input_files'],m['successfully_indexed_files'],m['newly_indexed_files'],m['failed_files'])==(1,1,1,0)
    again=case.run()
    assert again['ingestion_metrics']['skipped_files']==1
    assert again['ingestion_metrics']['successfully_indexed_files']==1
    assert again['ingestion_metrics']['newly_indexed_files']==0
    assert again['ingestion_metrics']['actual_embedded_chunk_count'] is None
    assert again['skipped']==1
    path=case.root/'reports'/f"{again['execution_id']}.json"
    assert json.loads(path.read_text())['ingestion_metrics']==again['ingestion_metrics']


def test_daily_metrics_quota_failure_does_not_count_deferred_as_failed(case):
    case.rows.append(article(2))
    case.client.file_search_stores.upload_to_file_search_store.side_effect=HTTPError(429)
    report=case.run()
    metrics=report['ingestion_metrics']
    assert metrics['total_input_files']==2
    assert metrics['failed_files']==1 and report['deferred']==1
    assert metrics['newly_indexed_files']==metrics['successfully_indexed_files']==0
    assert metrics['actual_embedded_chunk_count'] is None
