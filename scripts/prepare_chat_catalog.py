"""Read a public Release checkpoint into a separate local chat catalog. No Gemini/writes to GitHub."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from dotenv import dotenv_values
from src.assistant.service import load_catalog
from src.knowledge_base import FileSearchError

ROOT = Path(__file__).resolve().parents[1]


def gh_json(path):
    return json.loads(subprocess.check_output(['gh', 'api', path], stderr=subprocess.PIPE))


def prepare_catalog(repository, output, store):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise FileSearchError('Invalid repository name')
    release = gh_json(f'repos/{repository}/releases/tags/optibot-daily-state')
    assets = []
    for page in range(1, 101):
        rows = gh_json(f'repos/{repository}/releases/{release["id"]}/assets?per_page=100&page={page}')
        assets.extend(a for a in rows if re.fullmatch(r'checkpoint-\d+-[a-f0-9]{64}\.json', a.get('name', ''))
                      and a.get('state') == 'uploaded')
        if len(rows) < 100:
            break
    else:
        raise FileSearchError('Checkpoint pagination limit exceeded')
    if not assets:
        raise FileSearchError('No completed checkpoint found')
    latest = max(assets, key=lambda a: a['id'])
    body = subprocess.check_output(['gh', 'api', f'repos/{repository}/releases/assets/{latest["id"]}',
                                    '-H', 'Accept: application/octet-stream'], stderr=subprocess.PIPE)
    digest = hashlib.sha256(body).hexdigest()
    if digest != latest['name'].rsplit('-', 1)[-1][:-5]:
        raise FileSearchError('Checkpoint checksum mismatch')
    snapshot = json.loads(body)['sync']
    if snapshot['store_name'] != store:
        raise FileSearchError('Snapshot does not match the configured Store')
    rows = []
    for article_id, entry in snapshot['articles'].items():
        if entry.get('active') and not entry.get('pending'):
            row = dict(entry['active'])
            row.update(id=int(article_id), status='ACTIVE', display_name=f"optibot-sha256-{row['sha256']}.md")
            rows.append(row)
    catalog = {'store_name': store, 'files': rows, 'generated_at': datetime.now(timezone.utc).isoformat(),
               'source_checkpoint': {'asset_id': latest['id'], 'sha256': digest}}
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + '.' + uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.chmod(0o644)  # Non-secret catalog must remain readable by container UID 10001.
        load_catalog([temporary], store)  # Reuse the same Article URL/identity validation as the CLI.
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return len(rows), latest['id']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', default='phuchau26/cinder-lattice')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/web/assistant-catalog.json')
    args = parser.parse_args()
    store = os.getenv('GEMINI_FILE_SEARCH_STORE_NAME') or dotenv_values(ROOT / '.env').get('GEMINI_FILE_SEARCH_STORE_NAME', '')
    try:
        count, asset = prepare_catalog(args.repository, args.output, store)
        print(f'Prepared local chat catalog from checkpoint {asset}: {count} source identities. No production state was written.')
        return 0
    except Exception:
        print('Cannot prepare chat catalog. Check GitHub CLI access, Store configuration and checkpoint validity. No production writes made.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
