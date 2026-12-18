"""Run OptiBot against an existing Store, without modifying its documents."""

import argparse
from dataclasses import asdict
import json
import logging
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from src.assistant.config import SYSTEM_PROMPT
from src.assistant.service import ask_assistant, load_catalog
from src.knowledge_base import FileSearchError

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--question')
    parser.add_argument('--catalog', type=Path, action='append', help='Repeat for each ingestion report')
    parser.add_argument('--show-prompt', action='store_true', help='Print exact prompt offline, then exit')
    parser.add_argument('--json', action='store_true', help='Include native citations and raw answer diagnostics')
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    if args.show_prompt:
        print(SYSTEM_PROMPT)
        return 0
    if not args.question or not args.catalog:
        parser.error('--question and at least one --catalog are required')
    load_dotenv(ROOT / '.env')
    key = os.getenv('GEMINI_API_KEY', '').strip()
    if not key or key == 'your_gemini_api_key_here':
        print('Configure GEMINI_API_KEY; no Store will be created.', file=sys.stderr)
        return 1
    for name in ('google', 'httpx', 'httpx2', 'httpcore'):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    try:
        catalog = load_catalog(args.catalog, os.getenv('GEMINI_FILE_SEARCH_STORE_NAME', '').strip())
        with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000)) as client:
            reply = ask_assistant(client, catalog, args.question)
        output = json.dumps(asdict(reply), ensure_ascii=False, indent=2) if args.json else reply.answer
        print(output.replace(key, '[REDACTED]'))
        return 0
    except errors.APIError as error:
        code = error.code if isinstance(error.code, int) else 'unknown'
        print(f'Gemini API failed (HTTP {code}); no Store or Billing changes.', file=sys.stderr)
    except FileSearchError as error:
        print(str(error).replace(key, '[REDACTED]'), file=sys.stderr)
    except Exception:
        print('Assistant request failed; raw exception suppressed to protect credentials.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
