"""Atomic local state and optional synchronous remote checkpoint envelopes."""

import hashlib
import json
import logging
from pathlib import Path
import re

from src.knowledge_base import FileSearchError
from src.knowledge_base.ingestion import save_report
from .remote import CheckpointError

LOGGER = logging.getLogger(__name__)


def content_hash(record):
    # Timestamp-only edits are not a content change. HTML, title and URL are.
    body = {k: record[k] for k in ('id', 'title', 'url', 'html_content')}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def valid_document(name, store):
    return isinstance(name, str) and bool(re.fullmatch(re.escape(store) + r'/documents/[A-Za-z0-9_-]+', name))


class State:
    def __init__(self, directory, store_name, remote=None):
        if not re.fullmatch(r'fileSearchStores/[A-Za-z0-9_-]+', store_name or ''):
            raise FileSearchError('An existing Store name is required')
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'sync.json'
        self.upload_path = self.directory / 'uploads.json'
        self.store_name, self.remote = store_name, remote
        if remote:
            # Remote is authoritative on an ephemeral runner; never silently reset.
            envelope = remote.load()
            self.restore(envelope)
        if not self.path.exists():
            raise FileSearchError('Daily state missing: bootstrap existing documents or explicitly initialize an empty Store')
        self.data = json.loads(self.path.read_text(encoding='utf-8'))
        self.validate(self.data)
        self.export_catalog()

    def validate(self, data):
        if (data.get('version') != 1 or data.get('store_name') != self.store_name
                or not isinstance(data.get('articles'), dict)):
            raise FileSearchError('Invalid daily state or wrong Store; refusing to reset')
        for article_id, item in data['articles'].items():
            if not article_id.isdigit() or int(article_id) <= 0 or not isinstance(item, dict):
                raise FileSearchError('Invalid Article checkpoint')
            for key in ('active', 'pending'):
                version = item.get(key)
                if version is None:
                    continue
                if (not isinstance(version, dict)
                        or not re.fullmatch(r'[a-f0-9]{64}', version.get('content_hash', ''))
                        or not re.fullmatch(r'[a-f0-9]{64}', version.get('sha256', ''))
                        or (key == 'active' and not valid_document(version.get('document_name'), self.store_name))
                        or (key == 'pending' and (not isinstance(version.get('markdown'), str)
                            or version.get('kind') not in {'added', 'updated'}))):
                    raise FileSearchError('Malformed daily version checkpoint')
                if version.get('document_name') and not valid_document(version['document_name'], self.store_name):
                    raise FileSearchError('Document outside configured Store')

    def restore(self, envelope):
        self.validate(envelope['sync'])
        uploads = envelope['uploads']
        if not isinstance(uploads, dict) or any(not k.startswith(self.store_name + ':') for k in uploads):
            raise FileSearchError('Invalid uploader checkpoint')
        save_report(self.path, envelope['sync'])
        save_report(self.upload_path, uploads)

    def save(self, *, durable=True):
        self.validate(self.data)
        save_report(self.path, self.data)
        if durable:
            self.checkpoint()
        self.export_catalog()

    def export_catalog(self):
        # Pending versions are withheld so the local Assistant fails closed during replacement.
        files = []
        for article_id, item in self.data['articles'].items():
            if item.get('active') and not item.get('pending'):
                row = dict(item['active'])
                row.update(id=int(article_id), status='ACTIVE', display_name=f"optibot-sha256-{row['sha256']}.md")
                files.append(row)
        save_report(self.directory / 'assistant-catalog.json', {'store_name': self.store_name, 'files': files})

    def checkpoint(self):
        if self.remote:
            uploads = json.loads(self.upload_path.read_text(encoding='utf-8')) if self.upload_path.exists() else {}
            try:
                self.remote.save({'sync': self.data, 'uploads': uploads})
            except CheckpointError as error:
                LOGGER.error('Durable checkpoint failed: %s', json.dumps(error.details))
                raise
            except Exception as error:
                wrapped = CheckpointError.unexpected(error)
                LOGGER.error('Durable checkpoint failed: %s', json.dumps(wrapped.details))
                raise wrapped from error


def initialize(directory, store_name):
    path = Path(directory) / 'sync.json'
    if path.exists():
        raise FileSearchError('State already exists; refusing to overwrite')
    save_report(path, {'version': 1, 'store_name': store_name, 'articles': {}})
