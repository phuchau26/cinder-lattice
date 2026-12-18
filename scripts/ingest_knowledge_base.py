"""Ingest existing Markdown into a configured Store; never crawl/clean/create a Store."""

import argparse
import json
import logging
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from src.knowledge_base import FileSearchError
from src.knowledge_base.ingestion import ingest_manifest, save_report
from src.knowledge_base.locking import single_run
from src.knowledge_base.verification import verify_query

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "According to 'What happen if internet connection is lost?', what content keeps playing without internet and when do portal changes reach the player? Include file citations."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--report", type=Path, default=ROOT / "data/knowledge_base/ingestion.json")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--verify-query", action="store_true", help="One real retrieval request about the offline-playback article")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("google", "httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    store_name = os.getenv("GEMINI_FILE_SEARCH_STORE_NAME", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here" or not store_name:
        print("Configure GEMINI_API_KEY and GEMINI_FILE_SEARCH_STORE_NAME; no new Store will be created.", file=sys.stderr)
        return 1
    try:
        with single_run(ROOT / ".file_search_test.lock"):
            with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000)) as client:
                report = ingest_manifest(client, store_name, args.manifest, ROOT / "data/.file_search_state.json",
                                         args.report, timeout_seconds=args.timeout)
                if args.verify_query and report["active"] == report["total_input"]:
                    verification = verify_query(client, report, QUESTION, 360016376793)
                    serialized = json.dumps(verification, ensure_ascii=False).replace(api_key, "[REDACTED]")
                    verification = json.loads(serialized)
                    save_report(args.report.with_name(args.report.stem + "-query.json"), verification)
                    print(json.dumps(verification, ensure_ascii=False, indent=2))
                    if not verification["expected_article_cited"]:
                        print("Retrieval verification failed: expected article was not cited.", file=sys.stderr)
                        return 1
                summary = {key: report[key] for key in ("store_name", "total_input", "active", "uploaded_new", "skipped", "failed", "pending", "youtube_mentions", "youtube_coverage")}
                print(json.dumps(summary, ensure_ascii=False, indent=2).replace(api_key, "[REDACTED]"))
                print(f"Checkpoint report: {args.report}")
                return 0 if report["active"] == report["total_input"] else 1
    except errors.APIError as error:
        code = error.code if isinstance(error.code, int) else "unknown"
        print(f"Gemini API failed (HTTP {code}); no Billing or Store configuration changed.", file=sys.stderr)
    except FileSearchError as error:
        print(str(error).replace(api_key, "[REDACTED]"), file=sys.stderr)
    except Exception:
        print("Ingestion failed; inspect checkpoint/operation state. Raw exception suppressed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
