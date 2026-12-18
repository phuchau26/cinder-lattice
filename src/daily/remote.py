"""Quota-aware, exclusive, checksum-verified Release checkpoint publication."""

from contextlib import AbstractContextManager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import logging
import math
import os
import random
import re
from threading import RLock
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import requests

from .errors import CheckpointError, safe_headers
from .runtime import check_deadline

TAG = 'optibot-daily-state'
ASSET = re.compile(r'checkpoint-\d+-([a-f0-9]{64})\.json')
LOCK = 'checkpoint-writer-lock.json'
LOGGER = logging.getLogger(__name__)


class ReleaseCheckpoint(AbstractContextManager):
    def __init__(self, repository, token, *, session=None, sleep=time.sleep,
                 clock=time.monotonic, now=time.time, jitter=random.random,
                 attempts=5, max_wait=3700, write_interval=10, prune_every=20,
                 deadline=None, cleanup_timeout=120):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository or '') or not token:
            raise CheckpointError('GitHub repository/token required for persistent state')
        if attempts < 1 or max_wait < 0 or write_interval < 0 or prune_every < 1:
            raise ValueError('Invalid checkpoint retry/pacing configuration')
        self.repo, self.token, self.sleep = repository, token, sleep
        self.clock, self.now, self.jitter = clock, now, jitter
        self.attempts, self.max_wait = attempts, max_wait
        self.write_interval, self.prune_every = write_interval, prune_every
        self.deadline, self.cleanup_timeout = deadline, cleanup_timeout
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.base = f'https://api.github.com/repos/{repository}'
        self.release_id = None
        self.last_digest = None
        self._mutex = RLock()
        self._owner = uuid4().hex
        self._lock_id = None
        self._cache = None
        self._writes = 0
        self._last_write = None
        self._quota_until = 0
        self._quota_headers = {}
        self._closed = False
        self._prune_pending = False
        self._inflight = None

    def __exit__(self, kind, error, traceback):
        try:
            self.close()
        except CheckpointError as cleanup:
            LOGGER.error('Checkpoint lock release failed: %s', json.dumps(cleanup.details))
            if error is None:
                raise
        return False

    def _wait(self, seconds):
        # Split long quota waits into bounded intervals; never retry before reset.
        check_deadline(self.deadline, reserve=seconds, clock=self.clock)
        while seconds > 0:
            check_deadline(self.deadline, clock=self.clock)
            part = min(30, seconds)
            self.sleep(part)
            seconds -= part

    def _number(self, value):
        try:
            result = float(value)
            return result if math.isfinite(result) and result >= 0 else None
        except (TypeError, ValueError):
            return None

    def _delay(self, headers, category, attempt):
        delay = min(60, 2 ** attempt) + self.jitter()
        retry = headers.get('retry-after')
        if retry:
            seconds = self._number(retry)
            if seconds is None:
                try:
                    seconds = max(0, parsedate_to_datetime(retry).timestamp() - self.now())
                except (ValueError, TypeError, OverflowError):
                    seconds = None
            if seconds is not None:
                delay = max(delay, seconds)
        if category == 'primary_rate_limit':
            reset = self._number(headers.get('x-ratelimit-reset'))
            if reset is not None:
                delay = max(delay, reset - self.now() + 1)
            else:
                delay = max(delay, 60)
        elif category == 'secondary_rate_limit' and not retry:
            delay = max(delay, 60 * 2 ** attempt)
        return delay

    def _classify(self, status, headers, message):
        if status in (403, 429):
            if headers.get('x-ratelimit-remaining') == '0':
                return 'primary_rate_limit'
            if status == 429 or 'retry-after' in headers or any(
                    phrase in message.lower() for phrase in ('secondary rate limit', 'abuse detection', 'rate limit exceeded')):
                return 'secondary_rate_limit'
        return 'transient_http' if status in (500, 502, 503, 504) else 'permanent_http'

    def request(self, method, url, *, binary=False, expected=(200,), recover=None, **kwargs):
        waited = 0
        endpoint = urlsplit(url).path  # No query, credentials, or arbitrary headers in logs.
        for attempt in range(self.attempts):
            check_deadline(self.deadline, clock=self.clock)
            pacing = max(0, self._quota_until - self.now())
            if method in ('POST', 'DELETE') and self._last_write is not None:
                pacing = max(pacing, self.write_interval - (self.clock() - self._last_write))
            if pacing:
                if waited + pacing > self.max_wait:
                    raise CheckpointError('Quota reset exceeds checkpoint wait budget', category='primary_rate_limit',
                                          headers=self._quota_headers, method=method, endpoint=endpoint, secrets=(self.token,))
                self._wait(pacing); waited += pacing
            response = None
            try:
                if method in ('POST', 'DELETE'):
                    self._last_write = self.clock()
                remaining = self.deadline - self.clock() if self.deadline is not None else 120
                response = self.session.request(method, url, timeout=(min(5, remaining / 2), min(60, remaining / 2)),
                    headers={'Authorization': f'Bearer {self.token}',
                             'Accept': 'application/octet-stream' if binary else 'application/vnd.github+json',
                             'Content-Type': 'application/octet-stream' if method == 'POST' and 'data' in kwargs else 'application/json',
                             'X-GitHub-Api-Version': '2022-11-28'}, **kwargs)
                headers = {str(k).lower(): str(v) for k, v in getattr(response, 'headers', {}).items()}
                if headers.get('x-ratelimit-remaining') == '0':
                    self._quota_until = self._number(headers.get('x-ratelimit-reset')) or 0
                    self._quota_headers = safe_headers(headers, (self.token,))
                if response.status_code in expected:
                    return response
                try:
                    payload = response.json()
                    message = payload.get('message', 'GitHub request rejected') if isinstance(payload, dict) else 'GitHub request rejected'
                except ValueError:
                    message = 'GitHub returned a non-JSON error'
                cause = requests.HTTPError(str(message), response=response)
                category = self._classify(response.status_code, headers, str(message))
                error = CheckpointError(message, category=category, status=response.status_code,
                    original_type=type(cause).__name__, headers=headers, method=method, endpoint=endpoint, secrets=(self.token,))
                response.close()
            except requests.RequestException as cause:
                headers = {}
                transient = isinstance(cause, (requests.Timeout, requests.ConnectionError)) and not isinstance(cause, requests.exceptions.SSLError)
                category = 'transient_network' if transient else 'permanent_network'
                error = CheckpointError(str(cause), category=category, original_type=type(cause).__name__,
                                        method=method, endpoint=endpoint, secrets=(self.token,))
                # The exception binding is cleared after except; keep the original object.
                original = cause
            else:
                original = cause
            retryable = category in ('primary_rate_limit', 'secondary_rate_limit', 'transient_http', 'transient_network')
            error.details['attempt'] = attempt + 1
            # Same-name POST retries are safe only after reconciling an ambiguous result.
            if recover and (category in ('transient_http', 'transient_network') or error.code == 422):
                LOGGER.warning('Reconciling ambiguous/conflicting checkpoint response: %s', json.dumps(error.details))
                try:
                    recovered = recover()
                except CheckpointError as reconciliation:
                    reconciliation.details['recovery_of'] = error.details
                    raise reconciliation from original
                if recovered is not None:
                    return recovered
            if (not retryable or attempt + 1 == self.attempts
                    or (method == 'POST' and recover is None and category in ('transient_http', 'transient_network'))):
                LOGGER.error('Checkpoint request failed: %s', json.dumps(error.details))
                raise error from original
            delay = self._delay(headers, category, attempt)
            error.details.update(attempt=attempt + 1, retry_delay_seconds=round(delay, 3))
            LOGGER.warning('Checkpoint retry: %s', json.dumps(error.details))
            if waited + delay > self.max_wait:
                raise error from original
            try:
                self._wait(delay)
            except CheckpointError as budget:
                budget.details['blocked_retry'] = error.details
                raise budget from original
            waited += delay
        raise AssertionError('Unreachable retry loop')

    def release(self, *, create=False):
        if self.release_id:
            return self.release_id
        response = self.request('GET', self.base + '/releases/tags/' + TAG, expected=(200, 404))
        if response.status_code == 404 and create:
            response.close()
            response = self.request('POST', self.base + '/releases', expected=(201,), json={
                'tag_name': TAG, 'target_commitish': os.getenv('GITHUB_SHA') or 'main',
                'name': 'OptiBot daily checkpoints', 'prerelease': True,
                'body': 'Public Help Center sync metadata only; no credentials.'})
        try:
            if response.status_code != 200 and not (create and response.status_code == 201):
                raise CheckpointError('Checkpoint release unavailable; publish bootstrap first', status=response.status_code)
            self.release_id = response.json()['id']
            return self.release_id
        finally:
            response.close()

    def _all_assets(self):
        assets = []
        for page in range(1, 100):
            response = self.request('GET', self.base + f'/releases/{self.release()}/assets', params={'per_page': 100, 'page': page})
            try:
                rows = response.json()
                assets.extend(rows)
                if len(rows) < 100:
                    return assets
            finally:
                response.close()
        raise CheckpointError('Checkpoint pagination limit exceeded')

    def assets(self):
        return sorted((a for a in self._all_assets() if ASSET.fullmatch(a.get('name', '')) and a.get('state') == 'uploaded'), key=lambda a: a['id'], reverse=True)

    def _verify(self, asset, body=None):
        response = self.request('GET', self.base + f"/releases/assets/{asset['id']}", binary=True)
        try:
            actual = response.content
            expected = hashlib.sha256(body).hexdigest() if body is not None else ASSET.fullmatch(asset['name']).group(1)
            if (asset.get('state') != 'uploaded' or asset.get('size') != len(actual)
                    or hashlib.sha256(actual).hexdigest() != expected):
                raise CheckpointError('Checkpoint checksum/size failed; no stale fallback or pruning', category='integrity')
            return actual
        finally:
            response.close()

    def _upload(self, name, body):
        def recover():
            matches = [a for a in self._all_assets() if a.get('name') == name]
            if not matches:
                return None
            if len(matches) != 1 or matches[0].get('state') != 'uploaded':
                raise CheckpointError('Ambiguous asset upload; preserve checkpoint and inspect asset', category='conflict')
            asset = matches[0]
            if name == LOCK:
                response = self.request('GET', self.base + f"/releases/assets/{asset['id']}", binary=True)
                try:
                    if response.content != body:
                        raise CheckpointError('Another writer owns the checkpoint lock; never steal it', category='conflict', status=422)
                finally:
                    response.close()
            else:
                self._verify(asset, body)
            return SimpleNamespace(status_code=201, json=lambda: asset, close=lambda: None)
        response = self.request('POST', f'https://uploads.github.com/repos/{self.repo}/releases/{self.release()}/assets',
                                params={'name': name}, data=body, expected=(201,), recover=recover)
        try:
            asset = response.json()
            if (name == LOCK and asset.get('name') == LOCK and asset.get('state') == 'uploaded'
                    and asset.get('size') == len(body)):
                # A successful exclusive POST proves ownership even if readback fails.
                self._lock_id = asset['id']
            if self._inflight and self._inflight['name'] == name:
                self._inflight['asset'] = asset
            self._verify(asset, body)
            return asset
        finally:
            response.close()

    def _acquire(self):
        if self._closed:
            raise CheckpointError('Checkpoint writer is closed; create a fresh writer and load state', category='conflict')
        if self._lock_id is None:
            body = json.dumps({'owner': self._owner, 'run_id': os.getenv('GITHUB_RUN_ID'),
                               'run_attempt': os.getenv('GITHUB_RUN_ATTEMPT'),
                               'created_at': datetime.now(timezone.utc).isoformat()}, sort_keys=True).encode()
            asset = self._upload(LOCK, body)
            self._lock_id = asset['id']

    def load(self):
        with self._mutex:
            self.release()
            self._acquire()
            self._cache = self.assets()
            if not self._cache:
                raise CheckpointError('No durable bootstrap checkpoint; refusing to start empty')
            asset = self._cache[0]
            body = self._verify(asset)
            envelope = json.loads(body)
            self.last_digest = hashlib.sha256(body).hexdigest()
            self._inflight = None
            return envelope

    def save(self, envelope, *, initialize=False):
        with self._mutex:
            if self._closed:
                raise CheckpointError('Checkpoint writer is closed; create a fresh writer and load state', category='conflict')
            body = json.dumps(envelope, sort_keys=True, ensure_ascii=False).encode('utf-8')
            for secret in (self.token, os.getenv('GEMINI_API_KEY'), os.getenv('API_KEY')):
                if secret and secret.encode() in body:
                    raise CheckpointError('Refusing to persist credentials')
            digest = hashlib.sha256(body).hexdigest()
            if self._inflight and self._inflight['digest'] != digest:
                raise CheckpointError('Resolve the unconfirmed checkpoint before writing different state', category='conflict')
            if digest == self.last_digest and not initialize:
                if self._prune_pending:
                    self._prune()
                return
            self.release(create=initialize)
            self._acquire()
            if initialize:
                self._cache = self.assets()
                if self._cache:
                    raise CheckpointError('Remote checkpoint already exists; refusing replacement bootstrap', category='conflict')
            elif self._cache is None:
                raise CheckpointError('Load the authoritative checkpoint before writing', category='conflict')
            if self._inflight is None:
                self._inflight = {'name': f'checkpoint-{time.time_ns()}-{digest}.json', 'digest': digest, 'asset': None}
            asset = self._inflight['asset']
            if asset is None:
                asset = self._upload(self._inflight['name'], body)
            else:
                self._verify(asset, body)
            # Publication is committed only after a byte-for-byte checksum readback.
            self.last_digest = digest
            self._inflight = None
            self._cache.insert(0, asset)
            self._writes += 1
            if self._writes % self.prune_every == 0:
                self._prune()

    def _prune(self):
        self._prune_pending = True
        for old in list(self._cache[3:]):
            response = self.request('DELETE', self.base + f"/releases/assets/{old['id']}", expected=(204, 404))
            response.close()
            self._cache.remove(old)
        self._prune_pending = False

    def close(self):
        with self._mutex:
            if self._lock_id is not None:
                # Cleanup has a separate bounded reserve after the work deadline.
                self.deadline = self.clock() + self.cleanup_timeout
                response = self.request('DELETE', self.base + f'/releases/assets/{self._lock_id}', expected=(204, 404))
                response.close()
                self._lock_id = None
            self._closed = True
