"""Live public-API smoke test, capped at 3 articles until the next approved stage."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys
from uuid import uuid4

from src.scraper import HelpCenterError, InvalidResponseError
from src.scraper.client import BASE_URL, HelpCenterClient
from src.scraper.discovery import discover_articles
from src.scraper.fetcher import fetch_article

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)


def _write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--page-size", type=int, choices=range(1, 101), default=3)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/staging/help_center")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    directory = args.output_dir.resolve() / run_id
    report = {"source": BASE_URL, "locale": "en-us", "limit": args.limit,
              "discovered": 0, "fetched": 0, "missing": 0, "failed": 0, "articles": [], "errors": []}
    try:
        with HelpCenterClient() as client:
            discovery = discover_articles(
                client, limit=args.limit, page_size=args.page_size,
                on_page=lambda number, payload: _write_json(directory / "discovery" / f"page_{number:03}.json", payload),
            )
            report.update(discovered=len(discovery.articles), pages_fetched=discovery.pages_fetched,
                          duplicates_skipped=discovery.duplicates_skipped, more_available=discovery.more_available)
            for reference in discovery.articles:
                try:
                    article = fetch_article(
                        client, reference.id,
                        on_payload=lambda payload, article_id=reference.id: _write_json(
                            directory / "raw" / f"{article_id}.json", payload),
                    )
                    if article is None:
                        report["missing"] += 1
                        report["errors"].append({"id": reference.id, "kind": "not_found"})
                        continue
                    # Smoke-test heuristic only; not a general minimum article length.
                    if len(article.visible_text) < 80:
                        raise InvalidResponseError("Smoke check: article text is unexpectedly short; inspect raw JSON")
                    _write_json(directory / "articles" / f"{article.id}.json", asdict(article))
                    report["fetched"] += 1
                    report["articles"].append({
                        **{key: value for key, value in asdict(article).items() if key != "html_content"},
                        "html_chars": len(article.html_content),
                        "visible_text_chars": len(article.visible_text), "preview": article.visible_text[:180],
                    })
                    LOGGER.info("Verified article %d: %s; HTML=%d chars, readable text=%d chars",
                                article.id, article.title, len(article.html_content), len(article.visible_text))
                except HelpCenterError as error:
                    report["failed"] += 1
                    report["errors"].append({"id": reference.id, "kind": "fetch_failed", "message": str(error)})
                    LOGGER.error("Article %d: %s", reference.id, error)
        success = report["fetched"] == args.limit and not report["failed"] and not report["missing"]
        report["success"] = bool(success)
        return 0 if success else 1
    except HelpCenterError as error:
        report["error"] = str(error)
        report["success"] = False
        LOGGER.error("%s", error)
        return 1
    finally:
        _write_json(directory / "manifest.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"Raw staging: {directory}")


if __name__ == "__main__":
    raise SystemExit(main())
