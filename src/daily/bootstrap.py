"""Offline adoption of verified ingestion reports and original raw articles."""

from dataclasses import asdict
import json
from pathlib import Path

from src.assistant.service import load_catalog
from src.cleaner.converter import article_from_record, render_article
from src.knowledge_base import FileSearchError
from src.knowledge_base.ingestion import load_manifest, save_report
from .state import content_hash


def bootstrap(directory, store_name, catalogs):
    destination = Path(directory) / 'sync.json'
    if destination.exists():
        raise FileSearchError('Existing daily state must not be overwritten')
    combined = load_catalog(catalogs, store_name)
    sources = {}
    for path in catalogs:
        report = json.loads(Path(path).read_text(encoding='utf-8'))
        manifest_path = Path(report['source_manifest'])
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        files = load_manifest(manifest_path, expected_count=manifest['total_input'])
        source_root = Path(manifest['source_manifest']).parent / 'articles'
        for file in files:
            raw = asdict(article_from_record(json.loads((source_root / f'{file.id}.json').read_text(encoding='utf-8'))))
            if render_article(raw).replace('\r\n', '\n') != file.path.read_text(encoding='utf-8'):
                raise FileSearchError('Bootstrap raw source does not match ingested Markdown')
            sources[file.id] = (raw, file.sha256)
    articles = {}
    for row in combined['files']:
        raw, digest = sources[row['id']]
        if digest != row['sha256']:
            raise FileSearchError('Bootstrap catalog hash mismatch')
        articles[str(row['id'])] = {'active': {
            'content_hash': content_hash(raw), 'sha256': digest,
            'document_name': row['document_name'], 'article_url': row['article_url'],
            'title': raw['title'], 'updated_at': raw['updated_at']}}
    save_report(destination, {'version': 1, 'store_name': store_name, 'articles': articles})
    return len(articles)
