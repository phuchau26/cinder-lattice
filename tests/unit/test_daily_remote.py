"""Release persistence tested with an in-memory GitHub HTTP API, no network."""
import hashlib
import json
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock
import pytest
import requests
from threading import Lock
from src.daily.remote import ASSET, CheckpointError, ReleaseCheckpoint
from src.daily.state import State

STORE='fileSearchStores/unit-store'


class MemoryGitHub:
    def __init__(self):
        self.assets={};self.payloads={};self.counter=0;self.calls=[];self.trust_env=True
        self.mutex=Lock()
    def response(self,status=200,value=None,body=b'',headers=None):
        return Obj(status_code=status,json=lambda:value,content=body,headers=headers or {},close=lambda:None)
    def request(self,method,url,**kwargs):
        with self.mutex:
            return self.respond(method,url,**kwargs)

    def respond(self,method,url,**kwargs):
        self.calls.append((method,url,kwargs))
        if '/releases/tags/' in url:return self.response(value={'id':1})
        if 'uploads.github.com' in url:
            self.counter+=1;body=kwargs['data'];name=kwargs['params']['name']
            if any(a['name']==name for a in self.assets.values()):
                return self.response(422, {'message':'Validation Failed: already_exists'})
            item={'id':self.counter,'state':'uploaded','name':name,'size':len(body),'digest':'sha256:'+hashlib.sha256(body).hexdigest()}
            self.assets[self.counter]=item;self.payloads[self.counter]=body
            return self.response(201,item)
        if '/releases/1/assets' in url:return self.response(value=list(self.assets.values()))
        number=int(url.rsplit('/',1)[-1])
        if method=='DELETE':self.assets.pop(number);self.payloads.pop(number);return self.response(204)
        return self.response(body=self.payloads[number])


@pytest.fixture
def remote():
    session=MemoryGitHub()
    return ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None,write_interval=0,prune_every=1),session


def envelope():
    return {'sync':{'version':1,'store_name':STORE,'articles':{}},'uploads':{}}


def test_publish_restore_fresh_runner_and_no_git_state(remote,tmp_path):
    backend,session=remote;body=envelope()
    backend.save(body,initialize=True)
    backend.close()
    restored=ReleaseCheckpoint('owner/repo','unit-token',session=session)
    state=State(tmp_path,STORE,restored)
    assert state.data==body['sync']
    assert json.loads(state.upload_path.read_text())=={}
    assert not session.trust_env
    assert all(c[2]['headers']['Authorization']=='Bearer unit-token' for c in session.calls)


def test_same_snapshot_not_reuploaded_and_rotates_three_generations(remote):
    backend,session=remote
    data=envelope();backend.save(data,initialize=True);backend.save(data)
    assert len([a for a in session.assets.values() if ASSET.fullmatch(a['name'])])==1
    for n in range(5):
        data['sync']['generation']=n;backend.save(data)
    assert len([a for a in session.assets.values() if ASSET.fullmatch(a['name'])])==3
    assert backend.load()==data


def test_bad_latest_checksum_never_falls_back(remote):
    backend,session=remote;backend.save(envelope(),initialize=True)
    latest=max(session.assets);session.payloads[latest]=b'corrupted'
    with pytest.raises(CheckpointError):backend.load()


def test_missing_state_does_not_initialize_implicitly(remote):
    backend,_=remote
    with pytest.raises(CheckpointError):backend.load()


def test_remote_bootstrap_never_overwrites_existing(remote):
    backend,_=remote;backend.save(envelope(),initialize=True)
    backend.close()
    other=ReleaseCheckpoint('owner/repo','unit-token',session=backend.session)
    with pytest.raises(CheckpointError):other.save(envelope(),initialize=True)


def test_credentials_refused_before_request(remote,monkeypatch):
    backend,session=remote
    monkeypatch.setenv('GEMINI_API_KEY','secret-test')
    data=envelope();data['oops']='secret-test'
    with pytest.raises(CheckpointError):backend.save(data)
    assert not session.calls


def test_unconfirmed_post_retries_only_same_asset_name(remote):
    backend,session=remote
    original=session.request
    def fail(method,url,**kwargs):
        if method=='POST':raise requests.Timeout('token must not leak')
        return original(method,url,**kwargs)
    session.request=MagicMock(side_effect=fail)
    with pytest.raises(CheckpointError):backend.save(envelope())
    posts = [c for c in session.request.call_args_list if c.args[0]=='POST']
    assert len(posts)==backend.attempts
    assert len({c.kwargs['params']['name'] for c in posts})==1


def test_safe_get_retries_transient(remote):
    backend,session=remote
    original=session.request
    count=0
    def transient(method,url,**kwargs):
        nonlocal count
        count+=1
        if count==1:return session.response(503)
        return original(method,url,**kwargs)
    session.request=transient
    assert backend.release()==1 and count==2


def test_wrong_store_restore_refuses_before_writing(remote,tmp_path):
    backend,session=remote;backend.save(envelope(),initialize=True)
    with pytest.raises(Exception):State(tmp_path,'fileSearchStores/other',backend)
    assert not (tmp_path/'sync.json').exists()


class Clock:
    def __init__(self):self.value=1000.;self.waits=[]
    def sleep(self,seconds):self.waits.append(seconds);self.value+=seconds


def retry_backend(session, clock, **kwargs):
    return ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=clock.sleep,
        clock=lambda:clock.value,now=lambda:clock.value,jitter=lambda:0.25,write_interval=0,**kwargs)


@pytest.mark.parametrize('status,headers,message,category,minimum',[
    (403,{'X-RateLimit-Remaining':'0','X-RateLimit-Reset':'1010'},'API rate limit exceeded','primary_rate_limit',11),
    (429,{'Retry-After':'7'},'Too many requests','secondary_rate_limit',7),
    (403,{'Retry-After':'8'},'Secondary rate limit','secondary_rate_limit',8),
    (403,{},'You have exceeded a secondary rate limit','secondary_rate_limit',60),
    (429,{'Retry-After':'Thu, 01 Jan 1970 00:16:50 GMT'},'Throttled','secondary_rate_limit',10),
    (503,{},'Unavailable','transient_http',1.25),
])
def test_retry_categories_headers_and_waits(status,headers,message,category,minimum,caplog):
    clock=Clock();session=MemoryGitHub()
    session.request=MagicMock(side_effect=[session.response(status,{'message':message},headers=headers),session.response(200,{})])
    backend=retry_backend(session,clock)
    assert backend.request('GET',backend.base+'/test').status_code==200
    assert sum(clock.waits)>=minimum
    assert category in caplog.text
    assert session.request.call_count==2
    assert all(wait<=30 for wait in clock.waits)


@pytest.mark.parametrize('status',[401,403,404,422])
def test_permanent_http_preserves_original_status_without_retry(status,caplog):
    clock=Clock();session=MemoryGitHub()
    session.request=MagicMock(return_value=session.response(status,{'message':'Bad credentials; unit-token'},headers={
        'Authorization':'Bearer unit-token','Set-Cookie':'session=private',
        'X-GitHub-Request-Id':'req-123','X-RateLimit-Remaining':'99'}))
    backend=retry_backend(session,clock)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    error=caught.value
    assert error.code==status and error.details['category']=='permanent_http'
    assert error.details['original_exception_type']=='HTTPError'
    assert isinstance(error.__cause__,requests.HTTPError)
    assert error.details['headers']=={'x-github-request-id':'req-123','x-ratelimit-remaining':'99'}
    assert 'unit-token' not in str(error) and 'unit-token' not in caplog.text
    assert 'session=private' not in caplog.text and 'Authorization' not in caplog.text
    assert not clock.waits and session.request.call_count==1


@pytest.mark.parametrize('exception',[requests.Timeout('unit-token'),requests.ConnectionError('unit-token')])
def test_network_retry_jitter_and_preserved_final_cause(exception,caplog):
    clock=Clock();session=MemoryGitHub();session.request=MagicMock(side_effect=exception)
    backend=retry_backend(session,clock,attempts=3)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    assert caught.value.__cause__ is exception
    assert caught.value.details['original_exception_type']==type(exception).__name__
    assert caught.value.details['category']=='transient_network'
    assert clock.waits==[1.25,2.25]
    assert 'unit-token' not in caplog.text


def test_tls_failure_is_permanent():
    session=MemoryGitHub();clock=Clock();session.request=MagicMock(side_effect=requests.exceptions.SSLError('certificate invalid'))
    backend=retry_backend(session,clock)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    assert caught.value.details['category']=='permanent_network' and not clock.waits


def test_wait_budget_stops_instead_of_retrying_before_retry_after():
    session=MemoryGitHub();clock=Clock()
    session.request=MagicMock(return_value=session.response(429,{'message':'Throttled'},headers={'Retry-After':'100'}))
    backend=retry_backend(session,clock,max_wait=5)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    assert caught.value.details['headers']['retry-after']=='100'
    assert session.request.call_count==1 and not clock.waits


def test_proactive_primary_reset_and_write_pacing():
    session=MemoryGitHub();clock=Clock()
    session.request=MagicMock(side_effect=[session.response(200,{},headers={'X-RateLimit-Remaining':'0','X-RateLimit-Reset':'1005'}),session.response(200,{})])
    backend=retry_backend(session,clock)
    backend.request('GET',backend.base+'/test');backend.request('GET',backend.base+'/test')
    assert sum(clock.waits)==5
    session.request=MagicMock(return_value=session.response(201,{}))
    backend.write_interval=10
    backend.request('POST',backend.base+'/test',expected=(201,))
    backend.request('POST',backend.base+'/test',expected=(201,))
    assert clock.waits[-1]==10


def test_lost_upload_ack_recovers_same_asset_and_verifies_it(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    original=session.request;failed=False
    def lost(method,url,**kwargs):
        nonlocal failed
        response=original(method,url,**kwargs)
        if method=='POST' and not failed:
            failed=True;raise requests.Timeout('response lost')
        return response
    session.request=lost
    data['sync']['generation']=1
    backend.save(data)
    checkpoints=[a for a in session.assets.values() if ASSET.fullmatch(a['name'])]
    assert len(checkpoints)==2
    assert backend.load()==data


def test_interrupted_post_retries_same_name_when_no_asset_was_created(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    original=session.request;names=[]
    def interrupted(method,url,**kwargs):
        if method=='POST':
            names.append(kwargs['params']['name'])
            if len(names)==1:raise requests.Timeout('request not delivered')
        return original(method,url,**kwargs)
    session.request=interrupted;data['sync']['generation']=1;backend.save(data)
    assert len(names)==2 and len(set(names))==1
    assert len([a for a in session.assets.values() if ASSET.fullmatch(a['name'])])==2


def test_integrity_failure_never_prunes_previous_good_asset(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    good=backend.last_digest;old=[a['id'] for a in session.assets.values() if ASSET.fullmatch(a['name'])]
    original=session.request
    def corrupt(method,url,**kwargs):
        response=original(method,url,**kwargs)
        if method=='GET' and '/releases/assets/' in url:
            return session.response(body=b'corrupted')
        return response
    session.request=corrupt;data['sync']['generation']=1
    with pytest.raises(CheckpointError):backend.save(data)
    assert backend.last_digest==good and all(i in session.assets for i in old)
    assert not any(c[0]=='DELETE' for c in session.calls)


def test_listing_is_cached_and_pruning_batched(remote):
    backend,session=remote;backend.prune_every=20;data=envelope();backend.save(data,initialize=True)
    lists=lambda:sum(method=='GET' and '/releases/1/assets' in url for method,url,_ in session.calls)
    initial=lists()
    for n in range(8):data['sync']['generation']=n;backend.save(data)
    assert lists()==initial
    assert not any(c[0]=='DELETE' for c in session.calls)
    posts=sum(c[0]=='POST' for c in session.calls)
    backend.save(data)
    assert sum(c[0]=='POST' for c in session.calls)==posts


def test_prune_failure_is_reported_and_can_be_retried(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    for n in range(2):data['sync']['generation']=n;backend.save(data)
    original=session.request
    def deny(method,url,**kwargs):
        if method=='DELETE':return session.response(403,{'message':'Forbidden'})
        return original(method,url,**kwargs)
    session.request=deny;data['sync']['generation']=3
    with pytest.raises(CheckpointError):backend.save(data)
    assert backend._prune_pending
    assert backend._cache[0]['id'] in session.assets
    session.request=original;backend.save(data)
    assert not backend._prune_pending and len(backend._cache)==3


def test_second_writer_cannot_acquire_lock_or_overwrite(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    other=ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None,write_interval=0)
    before=dict(session.payloads)
    with pytest.raises(CheckpointError) as caught:other.load()
    assert caught.value.details['category']=='conflict'
    assert session.payloads==before
    other.close()  # No owned lock: must not remove the first writer's lock.
    assert backend._lock_id in session.assets
    backend.close()
    fresh=ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None,write_interval=0)
    assert fresh.load()==data
    fresh.close()


def test_closed_stale_writer_cannot_overwrite_newer_checkpoint(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True);backend.close()
    with pytest.raises(CheckpointError):backend.save({'stale':True})


def test_unexpected_original_exception_survives_state_wrapper(tmp_path,monkeypatch,caplog):
    from src.daily.state import initialize
    monkeypatch.setenv('GEMINI_API_KEY','secret-value')
    initialize(tmp_path,STORE);state=State(tmp_path,STORE)
    original=ValueError('bad response secret-value')
    remote=MagicMock();remote.save.side_effect=original;state.remote=remote
    with pytest.raises(CheckpointError) as caught:state.checkpoint()
    assert caught.value.__cause__ is original
    assert caught.value.details['original_exception_type']=='ValueError'
    assert 'secret-value' not in str(caught.value) and 'secret-value' not in caplog.text


def test_structured_error_is_not_replaced_by_state_wrapper(tmp_path):
    from src.daily.state import initialize
    initialize(tmp_path,STORE);state=State(tmp_path,STORE)
    error=CheckpointError('Forbidden',status=403,category='permanent_http',headers={'X-GitHub-Request-Id':'abc'})
    remote=MagicMock();remote.save.side_effect=error;state.remote=remote
    with pytest.raises(CheckpointError) as caught:state.checkpoint()
    assert caught.value is error and caught.value.code==403



def test_simultaneous_writers_have_exactly_one_lock_owner(remote):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    first,session=remote
    second=ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None,write_interval=0)
    barrier=Barrier(2)
    def compete(backend):
        barrier.wait(timeout=5)
        try:backend.save(envelope(),initialize=True);return 'owner'
        except CheckpointError as error:return error.details['category']
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(compete,[first,second]))
    assert sorted(results)==['conflict','owner']
    assert len([a for a in session.assets.values() if ASSET.fullmatch(a['name'])])==1
    first.close();second.close()
    assert not any(a['name']=='checkpoint-writer-lock.json' for a in session.assets.values())


def test_failed_request_keeps_all_rate_headers_but_no_sensitive_headers(caplog):
    session=MemoryGitHub();clock=Clock()
    headers={'Retry-After':'4','X-RateLimit-Limit':'1000','X-RateLimit-Remaining':'0',
             'X-RateLimit-Reset':'1010','X-RateLimit-Resource':'core','X-RateLimit-Used':'1000',
             'X-GitHub-Request-Id':'diag-123','Authorization':'Bearer unit-token',
             'Set-Cookie':'session=hidden','X-Goog-Api-Key':'hidden-key'}
    session.request=MagicMock(return_value=session.response(403,{'message':'API rate limit exceeded'},headers=headers))
    backend=retry_backend(session,clock,attempts=1)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    data=caught.value.details
    assert data['headers']['retry-after']=='4' and data['headers']['x-ratelimit-reset']=='1010'
    assert data['headers']['x-ratelimit-remaining']=='0'
    assert len(data['headers'])==7
    assert all(word not in caplog.text for word in ['unit-token','session=hidden','hidden-key'])


def test_primary_limit_without_reset_waits_conservatively():
    session=MemoryGitHub();clock=Clock()
    session.request=MagicMock(side_effect=[session.response(403,{'message':'Rate limit exceeded'},headers={'X-RateLimit-Remaining':'0'}),session.response(200,{})])
    backend=retry_backend(session,clock)
    backend.request('GET',backend.base+'/test')
    assert sum(clock.waits)>=60



def test_readback_failure_retry_reuses_unconfirmed_asset(remote):
    backend,session=remote;data=envelope();backend.save(data,initialize=True)
    original=session.request;corrupt=True
    def readback(method,url,**kwargs):
        response=original(method,url,**kwargs)
        if corrupt and method=='GET' and '/releases/assets/' in url:return session.response(body=b'bad')
        return response
    session.request=readback;data['sync']['generation']=1
    with pytest.raises(CheckpointError):backend.save(data)
    posts=sum(method=='POST' for method,_,_ in session.calls)
    with pytest.raises(CheckpointError):backend.save({'different':'state'})
    with pytest.raises(CheckpointError):backend.save(envelope())
    corrupt=False;backend.save(data)
    assert sum(method=='POST' for method,_,_ in session.calls)==posts
    assert backend.load()==data



def test_bootstrap_publisher_reports_sanitized_original_error(tmp_path,monkeypatch,capsys):
    import scripts.publish_daily_state as publisher
    from src.daily.state import initialize
    initialize(tmp_path,STORE)
    monkeypatch.setenv('GH_TOKEN','unit-token')
    monkeypatch.setattr('sys.argv',['publish','--state-dir',str(tmp_path),'--repository','owner/repo'])
    backend=MagicMock();backend.__enter__.return_value=backend
    backend.save.side_effect=CheckpointError('Forbidden unit-token',status=403,category='permanent_http',original_type='HTTPError',secrets=('unit-token',))
    monkeypatch.setattr(publisher,'ReleaseCheckpoint',lambda *_:backend)
    assert publisher.main()==1
    output=capsys.readouterr().out
    assert '403' in output and 'HTTPError' in output and 'unit-token' not in output
    backend.__exit__.assert_called_once()



def test_work_deadline_prevents_long_rate_wait_and_keeps_cause():
    session=MemoryGitHub();clock=Clock()
    session.request=MagicMock(return_value=session.response(403,{'message':'API rate limit exceeded'},headers={'X-RateLimit-Remaining':'0','X-RateLimit-Reset':'1100'}))
    backend=retry_backend(session,clock,deadline=1010)
    with pytest.raises(CheckpointError) as caught:backend.request('GET',backend.base+'/test')
    assert caught.value.details['category']=='runtime_budget'
    assert caught.value.details['blocked_retry']['http_status']==403
    assert isinstance(caught.value.__cause__,requests.HTTPError)
    assert session.request.call_count==1 and not clock.waits


def test_close_has_cleanup_reserve_after_work_deadline(remote):
    backend,session=remote;backend.save(envelope(),initialize=True)
    good=backend.last_digest;backend.deadline=backend.clock()-1
    changed=envelope();changed['sync']['generation']=1
    with pytest.raises(CheckpointError):backend.save(changed)
    assert backend.last_digest==good
    backend.close()
    assert not any(a['name']=='checkpoint-writer-lock.json' for a in session.assets.values())
    assert len([a for a in session.assets.values() if ASSET.fullmatch(a['name'])])==1


def test_lock_acknowledged_before_failed_readback_is_cleaned_up(remote):
    backend,session=remote;backend.save(envelope(),initialize=True);backend.close()
    known={a['id'] for a in session.assets.values()};original=session.request
    def bad_lock_read(method,url,**kwargs):
        response=original(method,url,**kwargs)
        if method=='GET' and '/releases/assets/' in url:
            asset=session.assets[int(url.rsplit('/',1)[-1])]
            if asset['name']=='checkpoint-writer-lock.json':return session.response(body=b'broken')
        return response
    session.request=bad_lock_read
    fresh=ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None,write_interval=0)
    with pytest.raises(CheckpointError):
        with fresh:fresh.load()
    assert set(session.assets)==known


def test_sigterm_unwinds_owned_lock_and_restores_handler(remote):
    import signal
    from src.daily.runtime import termination_guard
    backend,session=remote;previous=signal.getsignal(signal.SIGTERM)
    with pytest.raises(CheckpointError) as caught:
        with termination_guard(),backend:
            backend.save(envelope(),initialize=True)
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM,None)
    assert caught.value.details['category']=='interrupted'
    assert signal.getsignal(signal.SIGTERM)==previous
    assert not any(a['name']=='checkpoint-writer-lock.json' for a in session.assets.values())


def simulate_remaining_uploads(index_seconds):
    clock=Clock();session=MemoryGitHub()
    backend=retry_backend(session,clock);backend.write_interval=10
    data=envelope();backend.save(data,initialize=True)
    for generation in range(3):
        data['sync']['generation']=generation;backend.save(data)
    backend.close()
    writer=retry_backend(session,clock);writer.write_interval=10
    writer.load();start=clock.value;request_times=[];original=session.request
    def timed(method,url,**kwargs):
        request_times.append((method,clock.value));return original(method,url,**kwargs)
    session.request=timed
    for article_id in range(201):
        for phase in ('submitting','operation','active'):
            if phase=='active':clock.sleep(index_seconds)
            data['sync']['generation']=[article_id,phase];writer.save(data)
    writer.close()
    maximum=0
    for _,point in request_times:
        maximum=max(maximum,sum(point-3600<t<=point for _,t in request_times))
    return {'minutes':(clock.value-start)/60,'posts':sum(m=='POST' for m,_ in request_times),
            'deletes':sum(m=='DELETE' for m,_ in request_times),'peak_requests_per_hour':maximum}


@pytest.mark.parametrize('index_seconds,lower,upper',[(10,200,205),(30,265,272)])
def test_201_upload_request_budget_and_timing(index_seconds,lower,upper):
    result=simulate_remaining_uploads(index_seconds)
    assert result['posts']==603 and result['deletes']==602
    assert lower<=result['minutes']<=upper
    assert result['peak_requests_per_hour']<1000



def test_lock_records_cloud_run_identity_for_manual_recovery(remote,monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID','12345');monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    backend,session=remote;backend.save(envelope(),initialize=True)
    lock=json.loads(session.payloads[backend._lock_id])
    assert lock['run_id']=='12345' and lock['run_attempt']=='2'
    backend.close()
