"""Convert an existing crawler dataset to Markdown without network access."""

import argparse
import json
from pathlib import Path
import sys

from src.cleaner import CleaningError
from src.cleaner.batch import process_batch

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path, help="Crawler run directory containing manifest.json and articles/")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/processed/articles")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        report = process_batch(args.input_dir, args.output_dir)
    except (CleaningError, OSError) as error:
        print(f"Cleaner failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
