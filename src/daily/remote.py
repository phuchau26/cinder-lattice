"""Synchronous durable checkpoints in Release assets, outside Git/cache."""

import hashlib
import json
import os
import re
import time
import requests
from src.knowledge_base import FileSearchError

TAG = 'optibot-daily-state'
ASSET = re.compile(r'checkpoint-\d+-([a-f0-9]{64})\.json')


class CheckpointError(FileSearchError):
    pass


class ReleaseCheckpoint:
    def __init__(self, repository, token, *, session=None, sleep=time.sleep):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository or '') or not token:
            raise CheckpointError('GitHub repository/token required for persistent state')
        self.repo, self.token, self.sleep = repository, token, sleep
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.base = f'https://api.github.com/repos/{repository}'
        self.release_id = None
        self.last_digest = None

    def request(self, method, url, *, binary=False, **kwargs):
        for attempt in range(3):
            try:
                response = self.session.request(method, url, timeout=(5, 60),
                    headers={'Authorization': f'Bearer {self.token}',
                             'Accept': 'application/octet-stream' if binary else 'application/vnd.github+json',
                             'Content-Type': 'application/octet-stream' if method == 'POST' and 'data' in kwargs else 'application/json',
                             'X-GitHub-Api-Version': '2022-11-28'}, **kwargs)
            except requests.RequestException:
                if attempt == 2 or method == 'POST':
                    raise CheckpointError('GitHub checkpoint network failure; mutation halted') from None
                self.sleep(2 ** attempt)
                continue
            if response.status_code in {429, 500, 502, 503, 504} and method != 'POST' and attempt < 2:
                response.close(); self.sleep(2 ** attempt); continue
            return response

    def release(self, *, create=False):
        if self.release_id:
            return self.release_id
        response = self.request('GET', self.base + '/releases/tags/' + TAG)
        if response.status_code == 404 and create:
            response.close()
            response = self.request('POST', self.base + '/releases', json={
                'tag_name': TAG, 'target_commitish': os.getenv('GITHUB_SHA') or 'main',
                'name': 'OptiBot daily checkpoints', 'prerelease': True,
                'body': 'Public Help Center sync metadata only; no credentials.'})
        try:
            if response.status_code not in {200, 201}:
                raise CheckpointError('Checkpoint release unavailable; publish bootstrap first')
            self.release_id = response.json()['id']
            return self.release_id
        finally:
            response.close()

    def assets(self):
        assets = []
        for page in range(1, 100):
            response = self.request('GET', self.base + f'/releases/{self.release()}/assets', params={'per_page': 100, 'page': page})
            try:
                if response.status_code != 200:
                    raise CheckpointError('Cannot list durable checkpoints')
                rows = response.json()
                assets.extend(a for a in rows if ASSET.fullmatch(a.get('name', '')) and a.get('state') == 'uploaded')
                if len(rows) < 100:
                    return sorted(assets, key=lambda a: a['id'], reverse=True)
            finally:
                response.close()
        raise CheckpointError('Checkpoint pagination limit exceeded')

    def load(self):
        assets = self.assets()
        if not assets:
            raise CheckpointError('No durable bootstrap checkpoint; refusing to start empty')
        asset = assets[0]
        response = self.request('GET', self.base + f"/releases/assets/{asset['id']}", binary=True)
        try:
            body = response.content
            digest = ASSET.fullmatch(asset['name']).group(1)
            if response.status_code != 200 or hashlib.sha256(body).hexdigest() != digest:
                raise CheckpointError('Checkpoint checksum failed; refusing stale fallback')
            self.last_digest = digest
            return json.loads(body)
        finally:
            response.close()

    def save(self, envelope, *, initialize=False):
        body = json.dumps(envelope, sort_keys=True, ensure_ascii=False).encode('utf-8')
        for secret in (self.token, os.getenv('GEMINI_API_KEY'), os.getenv('API_KEY')):
            if secret and secret.encode() in body:
                raise CheckpointError('Refusing to persist credentials')
        digest = hashlib.sha256(body).hexdigest()
        if digest == self.last_digest:
            return
        self.release(create=initialize)
        if initialize and self.assets():
            raise CheckpointError('Remote checkpoint already exists; refusing replacement bootstrap')
        name = f'checkpoint-{time.time_ns()}-{digest}.json'
        url = f'https://uploads.github.com/repos/{self.repo}/releases/{self.release_id}/assets'
        response = self.request('POST', url, params={'name': name}, data=body)
        try:
            if response.status_code != 201:
                raise CheckpointError('Checkpoint upload unconfirmed; Gemini mutation halted')
            asset = response.json()
            if (asset.get('state') != 'uploaded' or asset.get('size') != len(body)
                    or asset.get('digest') not in (None, 'sha256:' + digest)):
                raise CheckpointError('Checkpoint integrity check failed')
            self.last_digest = digest
        finally:
            response.close()
        # Three generations; pruning happens only after the new snapshot is durable.
        try:
            for old in self.assets()[3:]:
                response = self.request('DELETE', self.base + f"/releases/assets/{old['id']}")
                response.close()
        except Exception:
            pass
