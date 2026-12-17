"""Run with: python -m scripts.test_file_search (makes real API calls)."""

import argparse
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from src.knowledge_base import FileSearchError
from src.knowledge_base.query import query_store
from src.knowledge_base.store_manager import get_or_create_store
from src.knowledge_base.uploader import upload_markdown

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger("optibot.file_search_test")


@contextmanager
def single_run(path: Path):
    """Avoid duplicate stores/uploads from concurrent local test runs."""
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise FileSearchError("Một test khác đang chạy; nếu đã crash, kiểm tra rồi xóa file lock.") from None
    try:
        os.close(descriptor)
        yield
    finally:
        path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=180, help="Indexing timeout in seconds")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("google", "httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        LOGGER.error("Thiếu GEMINI_API_KEY hợp lệ trong .env.")
        return 1
    counts = {"success": 0, "failed": 0, "skipped": 0}
    try:
        with single_run(ROOT / ".file_search_test.lock"):
            with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000)) as client:
                store = get_or_create_store(client, ROOT / ".env")
                try:
                    upload = upload_markdown(
                        client, store.name, ROOT / "tests/fixtures/retrieval_probe.md",
                        ROOT / "data/.file_search_state.json", timeout_seconds=args.timeout,
                    )
                except Exception:
                    counts["failed"] += 1
                    raise
                counts["success" if upload.uploaded else "skipped"] += 1
                result = query_store(
                    client, store.name,
                    "Chỉ dựa vào tài liệu trong File Search Store, mã khôi phục của thiết bị "
                    "Sao Mai trong kịch bản giả lập là gì? Trả lời kèm citation của file nguồn.",
                )
                # Defense in depth: never print a key even if echoed by an API response.
                def safe(value):
                    return value.replace(api_key, "[REDACTED]")
                print("Answer:", safe(result.answer))
                print("Citations:")
                for citation in result.citations:
                    print(safe(f"- {citation.file_name}: {citation.source}"))
                if "OPTIBOT-SAOMAI-7F29C4B1" not in result.answer or not result.citations:
                    raise FileSearchError("Retrieval FAIL: thiếu giá trị fixture hoặc file citation.")
                print("Retrieval PASS: đúng giá trị duy nhất và có file citation.")
                return 0
    except FileSearchError as error:
        LOGGER.error("%s", error)
    except errors.APIError as error:
        code = error.code if isinstance(error.code, int) else "unknown"
        LOGGER.error("Gemini API error (HTTP %s). Kiểm tra model/quyền/quota Free Tier; không bật Billing.", code)
    except Exception:
        LOGGER.error("Lỗi mạng, SDK hoặc state cục bộ. Không in exception để tránh lộ secret.")
    finally:
        LOGGER.info("Uploads indexed successfully=%d, failed_or_unconfirmed=%d, reused=%d",
                    counts["success"], counts["failed"], counts["skipped"])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
