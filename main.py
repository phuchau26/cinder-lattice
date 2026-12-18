"""Run the incremental Help Center -> Gemini pipeline once, then exit."""

from contextlib import nullcontext
import argparse
import json
import logging
import math
import os
from pathlib import Path
import sys
import time
from uuid import uuid4
from datetime import datetime, timezone
from dotenv import load_dotenv
from google import genai
from google.genai import types
from src.daily.bootstrap import bootstrap
from src.daily.pipeline import run_job
from src.daily.remote import CheckpointError, ReleaseCheckpoint
from src.daily.state import State, initialize
from src.daily.runtime import termination_guard
from src.knowledge_base.ingestion import save_report
from src.knowledge_base.locking import single_run
from src.scraper.client import HelpCenterClient

ROOT = Path(__file__).resolve().parent


def main(argv=None):
    started = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=Path('data/daily'))
    parser.add_argument('--report-dir', type=Path, default=Path('data/daily-reports'))
    parser.add_argument('--page-size', type=int, default=100)
    parser.add_argument('--max-pages', type=int, default=1000)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--max-duration', type=float, help='Cooperative work budget in seconds; cleanup has a separate reserve')
    parser.add_argument('--bootstrap-catalog', type=Path, action='append', help='Offline adoption, repeat per ingestion report, then exit')
    parser.add_argument('--initialize-empty', action='store_true', help='Only for an existing Store with no documents')
    args = parser.parse_args(argv)
    load_dotenv(ROOT / '.env')
    store = os.getenv('GEMINI_FILE_SEARCH_STORE_NAME', '').strip()
    key = os.getenv('GEMINI_API_KEY', '').strip() or os.getenv('API_KEY', '').strip()
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    for name in ('google', 'httpx', 'httpx2', 'httpcore'):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    report = None
    try:
        args.state_dir.mkdir(parents=True, exist_ok=True)
        with termination_guard(), single_run(args.state_dir / '.daily.lock'):
            if args.bootstrap_catalog:
                count = bootstrap(args.state_dir, store, args.bootstrap_catalog)
                print(f'Offline bootstrap: {count} existing articles; no API request.')
                return 0
            if not key or key == 'your_gemini_api_key_here' or not store:
                raise ValueError('Missing Gemini configuration')
            if args.timeout <= 0 or not 1 <= args.page_size <= 100 or args.max_pages <= 0:
                raise ValueError('Invalid job limits')
            if args.max_duration is not None and (not math.isfinite(args.max_duration) or args.max_duration <= 0):
                raise ValueError('Invalid job runtime budget')
            deadline = started + args.max_duration if args.max_duration is not None else None
            remote = None
            if os.getenv('DAILY_STATE_BACKEND', 'local') == 'github-release':
                remote = ReleaseCheckpoint(os.getenv('GITHUB_REPOSITORY'), os.getenv('GITHUB_TOKEN'), deadline=deadline)
            elif os.getenv('DAILY_STATE_BACKEND', 'local') != 'local':
                raise ValueError('Unknown state backend')
            with remote if remote else nullcontext():
                with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000)) as client:
                    if args.initialize_empty:
                        if remote or list(client.file_search_stores.documents.list(parent=store)):
                            raise ValueError('Initialization requires an empty Store and local backend')
                        initialize(args.state_dir, store)
                    state = State(args.state_dir, store, remote)
                    with HelpCenterClient() as http:
                        report = run_job(http, client, state, args.report_dir, page_size=args.page_size,
                                         max_pages=args.max_pages, timeout=args.timeout, deadline=deadline)
                    pipeline_success = report['success']
                    report.update(success=False, finalization_pending=True)
                    save_report(args.report_dir / (report['execution_id'] + '.json'), report)
            report.update(success=pipeline_success, started_at=started_at,
                          finished_at=datetime.now(timezone.utc).isoformat(),
                          duration_seconds=round(time.monotonic() - started, 3))
            report.pop('finalization_pending', None)
            save_report(args.report_dir / (report['execution_id'] + '.json'), report)
            print(json.dumps({k: report[k] for k in ('execution_id', 'total_discovered', 'added', 'updated', 'skipped', 'failed', 'duration_seconds', 'success')}))
            return 0 if report['success'] else 1
    except Exception as error:
        if report is None:
            report = {'execution_id': uuid4().hex, 'started_at': started_at,
                      'total_discovered': 0, 'added': 0, 'updated': 0, 'skipped': 0, 'failed': 0,
                      'phase': 'startup'}
        else:
            report['phase'] = 'finalization'
        report.update(success=False, error_type=type(error).__name__,
                      started_at=started_at,
                      timestamp=datetime.now(timezone.utc).isoformat(),
                      duration_seconds=round(time.monotonic() - started, 3),
                      message='Job failed; configuration/checkpoint retained. See sanitized diagnostics.')
        if isinstance(error, CheckpointError):
            report['checkpoint_error'] = error.details
        save_report(args.report_dir / (report['execution_id'] + '.json'), report)
        print(report['message'], file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
