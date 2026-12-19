"""Prepare isolated offline Docker audit inputs, without reading .env or production state."""
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1] / 'data/deployment-audit'
    (root / 'catalog').mkdir(parents=True, exist_ok=True)
    row = {'id': 123, 'title': 'Offline smoke fixture, not a real article',
           'article_url': 'https://support.optisigns.com/hc/en-us/articles/123-Smoke',
           'sha256': 'a' * 64, 'document_name': 'fileSearchStores/audit/documents/test',
           'display_name': 'optibot-sha256-' + 'a' * 64 + '.md', 'status': 'ACTIVE'}
    (root / 'catalog/assistant-catalog.json').write_text(json.dumps(
        {'store_name': 'fileSearchStores/audit', 'files': [row]}), encoding='utf-8')
    (root / 'audit.env').write_text(
        'GEMINI_API_KEY=offline-smoke-placeholder\nAPI_KEY=\nGITHUB_TOKEN=\n'
        'GEMINI_FILE_SEARCH_STORE_NAME=fileSearchStores/audit\n'
        'SITE_ADDRESS=http://:80\nHOST_BIND=127.0.0.1\nHTTP_PORT=18080\nHTTPS_PORT=18443\n'
        'CHAT_CATALOG_DIR=./data/deployment-audit/catalog\n'
        'DAILY_DATA_DIR=./data/deployment-audit/daily\n', encoding='utf-8')
    print('Prepared isolated fake Docker inputs in data/deployment-audit; no production reads/writes.')


if __name__ == '__main__':
    main()
