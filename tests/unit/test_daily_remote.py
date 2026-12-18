"""Release persistence tested with an in-memory GitHub HTTP API, no network."""
import hashlib
import json
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock
import pytest
import requests
from src.daily.remote import ASSET, CheckpointError, ReleaseCheckpoint
from src.daily.state import State

STORE='fileSearchStores/unit-store'


class MemoryGitHub:
    def __init__(self):
        self.assets={};self.payloads={};self.counter=0;self.calls=[];self.trust_env=True
    def response(self,status=200,value=None,body=b''):
        return Obj(status_code=status,json=lambda:value,content=body,close=lambda:None)
    def request(self,method,url,**kwargs):
        self.calls.append((method,url,kwargs))
        if '/releases/tags/' in url:return self.response(value={'id':1})
        if 'uploads.github.com' in url:
            self.counter+=1;body=kwargs['data'];name=kwargs['params']['name']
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
    return ReleaseCheckpoint('owner/repo','unit-token',session=session,sleep=lambda *_:None),session


def envelope():
    return {'sync':{'version':1,'store_name':STORE,'articles':{}},'uploads':{}}


def test_publish_restore_fresh_runner_and_no_git_state(remote,tmp_path):
    backend,session=remote;body=envelope()
    backend.save(body,initialize=True)
    restored=ReleaseCheckpoint('owner/repo','unit-token',session=session)
    state=State(tmp_path,STORE,restored)
    assert state.data==body['sync']
    assert json.loads(state.upload_path.read_text())=={}
    assert not session.trust_env
    assert all(c[2]['headers']['Authorization']=='Bearer unit-token' for c in session.calls)


def test_same_snapshot_not_reuploaded_and_rotates_three_generations(remote):
    backend,session=remote
    data=envelope();backend.save(data,initialize=True);backend.save(data)
    assert len(session.assets)==1
    for n in range(5):
        data['sync']['generation']=n;backend.save(data)
    assert len(session.assets)==3
    assert all(ASSET.fullmatch(a['name']) for a in session.assets.values())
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
    other=ReleaseCheckpoint('owner/repo','unit-token',session=backend.session)
    with pytest.raises(CheckpointError):other.save(envelope(),initialize=True)


def test_credentials_refused_before_request(remote,monkeypatch):
    backend,session=remote
    monkeypatch.setenv('GEMINI_API_KEY','secret-test')
    data=envelope();data['oops']='secret-test'
    with pytest.raises(CheckpointError):backend.save(data)
    assert not session.calls


def test_unconfirmed_post_not_retried_blindly(remote):
    backend,session=remote
    original=session.request
    def fail(method,url,**kwargs):
        if method=='POST':raise requests.Timeout('token must not leak')
        return original(method,url,**kwargs)
    session.request=MagicMock(side_effect=fail)
    with pytest.raises(CheckpointError):backend.save(envelope())
    assert sum(c.args[0]=='POST' for c in session.request.call_args_list)==1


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
