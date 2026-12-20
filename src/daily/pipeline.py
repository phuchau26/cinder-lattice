"""Discovery -> hash comparison -> Cleaner -> resumable upload -> old-version cleanup."""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import logging
import time
import requests
from uuid import uuid4

from src.cleaner.converter import render_article
from src.knowledge_base import FileSearchError
from src.knowledge_base.ingestion import save_report
from src.knowledge_base.metrics import file_metrics, log_metrics
from src.knowledge_base.uploader import upload_markdown
from src.scraper.discovery import discover_articles
from src.scraper.fetcher import fetch_article
from src.scraper import RateLimitError

from .state import content_hash, valid_document
from .remote import CheckpointError
from .runtime import check_deadline

LOGGER = logging.getLogger(__name__)


def error_code(error):
    code = 429 if isinstance(error, RateLimitError) else getattr(error, 'code', getattr(error, 'status_code', None))
    return code if isinstance(code, int) else None


def retry_read(call, *, sleep=time.sleep):
    """Retry safe reads/idempotent deletes, never ambiguous upload submissions."""
    for attempt in range(3):
        try:
            return call()
        except Exception as error:
            code = getattr(error, 'code', getattr(error, 'status_code', None))
            transient = (isinstance(error, (TimeoutError, ConnectionError, requests.Timeout, requests.ConnectionError))
                         or type(error).__name__ in {'ReadTimeout', 'ConnectTimeout', 'ConnectError', 'ReadError'}
                         or code in {429, 500, 502, 503, 504})
            if not transient or attempt == 2:
                raise
            sleep(2 ** attempt)


def require_active(client, name):
    document = retry_read(lambda: client.file_search_stores.documents.get(name=name))
    if document.name != name or getattr(document.state, 'value', document.state) != 'STATE_ACTIVE':
        raise FileSearchError('Document is not confirmed ACTIVE')


def finish_pending(client, state, item, *, timeout, deadline=None):
    check_deadline(deadline)
    pending = item['pending']
    body = pending['markdown'].encode('utf-8')
    if hashlib.sha256(body).hexdigest() != pending['sha256']:
        raise FileSearchError('Pending Markdown checksum mismatch')
    work = state.directory / 'pending.md'
    work.write_bytes(body)
    if not pending.get('document_name'):
        pending['phase'] = 'upload/indexing'
        state.save(durable=False)
        result = upload_markdown(client, state.store_name, work, state.upload_path,
                                 timeout_seconds=timeout, checkpoint=state.checkpoint, defer_completion=True,
                                 job_deadline=deadline)
        if not valid_document(result.document_name, state.store_name):
            raise FileSearchError('Uploader returned a document outside this Store')
        pending['document_name'] = result.document_name
        pending['upload_status'] = 'uploaded_new' if result.uploaded else 'reused'
        state.save(durable=False)
    require_active(client, pending['document_name'])
    old = item.get('active')
    if old and old['document_name'] != pending['document_name']:
        pending['phase'] = 'cleanup'
        state.save()
        # The ACTIVE check is mandatory on EVERY resume, not just the first run.
        def remove_old():
            check_deadline(deadline)
            # Check again after a potentially long checkpoint quota wait, and on retries.
            require_active(client, pending['document_name'])
            try:
                client.file_search_stores.documents.delete(name=old['document_name'], config={'force': True})
            except Exception as error:
                if getattr(error, 'code', None) != 404:
                    raise
        retry_read(remove_old)
        # Deletion must be observed, rather than assuming a successful HTTP response.
        try:
            retry_read(lambda: client.file_search_stores.documents.get(name=old['document_name']))
        except Exception as error:
            if getattr(error, 'code', None) != 404:
                raise
        else:
            raise FileSearchError('Old document deletion not yet confirmed; cleanup remains pending')
        # A later content reversion may legitimately recreate the deleted hash.
        if state.upload_path.exists():
            uploads = json.loads(state.upload_path.read_text(encoding='utf-8'))
            uploads.pop(state.store_name + ':' + old['sha256'], None)
            save_report(state.upload_path, uploads)
    disposition = pending['kind']
    status = pending.get('upload_status', 'reused')
    check_deadline(deadline)
    item['active'] = {k: v for k, v in pending.items() if k not in {'markdown', 'kind', 'upload_status', 'phase'}}
    del item['pending']
    state.save()
    return disposition, status


def run_job(http, client, state, report_dir, *, page_size=100, max_pages=1000, timeout=180,
            deadline=None, article_reserve=360):
    started = time.monotonic()
    report = {'execution_id': uuid4().hex, 'started_at': datetime.now(timezone.utc).isoformat(),
              'store_name': state.store_name, 'total_discovered': 0, 'added': 0, 'updated': 0,
              'skipped': 0, 'failed': 0, 'resumed': 0, 'articles': [], 'success': False}
    path = report_dir / (report['execution_id'] + '.json')

    input_total = 0

    def persist_report():
        rows = report['articles']
        successful = [row for row in rows if row['status'] != 'failed' and row.get('indexing') == 'ACTIVE']
        new = sum(row.get('upload_status') == 'uploaded_new' for row in successful)
        report['ingestion_metrics'] = file_metrics(input_total, len(successful), new, report['skipped'], report['failed'])
        save_report(path, report)
        log_metrics(LOGGER, report['ingestion_metrics'])

    def record(row):
        report['articles'].append(row)
        report[row['status']] += 1
        persist_report()
        LOGGER.info('Article %s: %s; upload=%s indexing=%s', row['id'], row['status'],
                    row.get('upload_status', 'not_started'), row.get('indexing', 'unconfirmed'))

    try:
        check_deadline(deadline)
        retry_read(lambda: client.file_search_stores.get(name=state.store_name))
        discovered_ids = set()
        def page_seen(number, payload):
            nonlocal input_total
            check_deadline(deadline)
            discovered_ids.update(a['id'] for a in payload.get('articles', []) if isinstance(a, dict) and type(a.get('id')) is int)
            report['total_discovered'] = len(discovered_ids)
            input_total = len(discovered_ids)
            report['pages_fetched'] = number
            persist_report()
        discovery = discover_articles(http, limit=2**63-1, page_size=page_size, max_pages=max_pages, on_page=page_seen)
        if discovery.more_available:
            raise FileSearchError('Incomplete discovery; job cannot claim a full synchronization')
        report['total_discovered'] = len(discovery.articles)
        report['duplicates_skipped'] = discovery.duplicates_skipped
        ids = [a.id for a in discovery.articles]
        ids += [int(k) for k, v in state.data['articles'].items() if v.get('pending') and int(k) not in ids]
        input_total = len(ids)
        for article_id in ids:
            try:
                check_deadline(deadline, reserve=article_reserve)
            except CheckpointError:
                report['halt_reason'] = 'Work budget reached; remaining articles deferred for safe resume'
                break
            row = {'id': article_id, 'status': 'failed', 'upload_status': 'not_started', 'indexing': 'unconfirmed'}
            item = state.data['articles'].setdefault(str(article_id), {})
            try:
                resumed = None
                if item.get('pending'):
                    resumed, row['upload_status'] = finish_pending(client, state, item, timeout=timeout, deadline=deadline)
                    report['resumed'] += 1
                article = fetch_article(http, article_id)
                check_deadline(deadline)
                if article is None:
                    raise FileSearchError('Article unavailable (404/410); existing document preserved')
                raw = asdict(article)
                digest = content_hash(raw)
                old = item.get('active')
                if old and old['content_hash'] == digest:
                    require_active(client, old['document_name'])
                    row.update(status=resumed or 'skipped', indexing='ACTIVE', document_name=old['document_name'])
                else:
                    kind = 'updated' if old else 'added'
                    markdown = render_article(raw)
                    item['pending'] = {'kind': kind, 'markdown': markdown, 'content_hash': digest,
                                       'sha256': hashlib.sha256(markdown.encode('utf-8')).hexdigest(),
                                       'title': article.title, 'article_url': article.url, 'updated_at': article.updated_at}
                    state.save(durable=False)  # Combined pending+submitting checkpoint is acknowledged before POST.
                    row['status'], row['upload_status'] = finish_pending(client, state, item, timeout=timeout, deadline=deadline)
                    row.update(indexing='ACTIVE', document_name=item['active']['document_name'])
            except Exception as error:
                # Never persist raw exception text/payloads or credentials.
                row.update(status='failed', error_type=type(error).__name__,
                           error_code=error_code(error),
                           error='Synchronization unconfirmed; checkpoint retained. Inspect pending state before retry.')
                row['phase'] = item.get('pending', {}).get('phase', 'fetch/clean/checkpoint')
                if isinstance(error, CheckpointError):
                    row['checkpoint_error'] = error.details
                record(row)
                if isinstance(error, CheckpointError):
                    report['halt_reason'] = 'Durable persistence unavailable; stopping before further mutations'
                    break
                if row['error_code'] in {401, 403, 429}:
                    report['halt_reason'] = 'Authentication/access/quota rejected; remaining articles not processed'
                    break
            else:
                record(row)
        report['deferred'] = len(ids) - len(report['articles'])
        report['success'] = report['failed'] == 0 and not report.get('halt_reason') and not any(v.get('pending') for v in state.data['articles'].values())
    except Exception as error:
        report['fatal_error'] = {'type': type(error).__name__, 'error_code': error_code(error),
                                 'message': 'Discovery, Store, or persistence failed; no reset performed'}
        if isinstance(error, CheckpointError):
            report['fatal_error']['checkpoint_error'] = error.details
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report['duration_seconds'] = round(time.monotonic() - started, 3)
        persist_report()
    return report
