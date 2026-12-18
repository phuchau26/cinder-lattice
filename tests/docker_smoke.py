"""Run inside the built image with --network none; no pytest dependency."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock, patch
from google.genai import types
sys.path.insert(0, str(Path.cwd()))
import main
from src.daily.state import initialize
from src.scraper.client import HelpCenterClient

STORE='fileSearchStores/unit-store'
class Missing(Exception):
    code=404


def smoke():
    row={'id':7,'title':'Setup','html_url':'https://support.optisigns.com/hc/en-us/articles/7-Setup',
         'updated_at':'2026-12-18T00:00:00Z','body':'<h2>Setup</h2><p>Save the asset.</p>'}
    docs={}; client=MagicMock()
    def get(**kwargs):
        if kwargs['name'] not in docs:raise Missing()
        return docs[kwargs['name']]
    def upload(**kwargs):
        digest=hashlib.sha256(Path(kwargs['file']).read_bytes()).hexdigest()
        name=STORE+'/documents/'+digest[:24]
        docs[name]=Obj(name=name,state='STATE_ACTIVE',display_name=kwargs['config']['display_name'],custom_metadata=[])
        return types.UploadToFileSearchStoreOperation(name=STORE+'/upload/operations/op',done=True,response={'document_name':name})
    client.file_search_stores.documents.list.side_effect=lambda **_:list(docs.values())
    client.file_search_stores.documents.get.side_effect=get
    client.file_search_stores.upload_to_file_search_store.side_effect=upload
    client.file_search_stores.documents.delete.side_effect=lambda **kw:docs.pop(kw['name'])
    session=MagicMock()
    def request(url,**kwargs):
        payload={'articles':[row],'next_page':None} if url.endswith('articles.json') else {'article':row}
        return Obj(status_code=200,headers={'Content-Type':'application/json'},json=lambda:payload,close=lambda:None)
    session.get.side_effect=request
    context=MagicMock();context.__enter__.return_value=client
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{'API_KEY':'unit-key','GEMINI_FILE_SEARCH_STORE_NAME':STORE},clear=True), patch.object(main,'load_dotenv'), patch.object(main.genai,'Client',return_value=context), patch.object(main,'HelpCenterClient',side_effect=lambda:HelpCenterClient(session=session,request_interval=0)):
        root=Path(temp);initialize(root/'state',STORE)
        args=['--state-dir',str(root/'state'),'--report-dir',str(root/'reports')]
        assert main.main(args)==0
        assert main.main(args)==0
        assert client.file_search_stores.upload_to_file_search_store.call_count==1
        row['body']='<p>Updated setup.</p>'
        assert main.main(args)==0
        assert len(docs)==1
        row['body']='<p>Another update.</p>'
        client.file_search_stores.upload_to_file_search_store.side_effect=RuntimeError('simulated indexing/upload failure')
        assert main.main(args)==1
        reports=[json.loads(p.read_text()) for p in (root/'reports').glob('*.json')]
        assert sorted(r['success'] for r in reports)==[False,True,True,True]
    print('Docker offline smoke PASS: added, skipped, updated/cleanup, failure exit code.')


if __name__=='__main__':smoke()
