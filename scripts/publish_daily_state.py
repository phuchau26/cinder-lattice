"""Explicit publication of an offline bootstrap; no Gemini requests."""
import argparse
import json
import os
from pathlib import Path
from src.daily.remote import ReleaseCheckpoint
from src.daily.state import State


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=Path('data/daily'))
    parser.add_argument('--repository', required=True)
    args = parser.parse_args()
    try:
        sync = json.loads((args.state_dir / 'sync.json').read_text(encoding='utf-8'))
        state = State(args.state_dir, sync['store_name'])
        uploads = args.state_dir / 'uploads.json'
        envelope = {'sync': state.data, 'uploads': json.loads(uploads.read_text()) if uploads.exists() else {}}
        ReleaseCheckpoint(args.repository, os.getenv('GH_TOKEN') or os.getenv('GITHUB_TOKEN')).save(envelope, initialize=True)
        print('Bootstrap published; no Gemini request made.')
        return 0
    except Exception:
        print('Bootstrap publication failed. Raw error suppressed.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
