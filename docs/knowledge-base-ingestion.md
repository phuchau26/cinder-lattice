# Gemini Knowledge Base ingestion

This step reads existing Cleaner output only. It never crawls, cleans, creates a
Store, deletes documents, changes Billing, or runs a daily job.

Configure `GEMINI_API_KEY`, `GEMINI_MODEL`, and the existing
`GEMINI_FILE_SEARCH_STORE_NAME` in `.env` using `.env.sample` as reference.
The configured Store must use `models/gemini-embedding-2`. A missing, inaccessible,
or incompatible Store is an error, not a reason to create a replacement.

## Run

From the repository root, with the 30 Markdown files available locally:

```powershell
python -m scripts.ingest_knowledge_base --manifest data/processed/articles/manifests/manifest-a3a39592b37143bdb5fee42f907f4777.json --report data/knowledge_base/ingestion-first.json --verify-query
```

Preflight validates all 30 entries, unique IDs/hashes, UTF-8 Markdown, metadata,
and Cleaner-recorded SHA-256 before the first upload. Windows manifest paths can
be relocated by basename within the manifest's article directory; hashes must
still match. Neither the manifest nor Markdown is rewritten.

The batch delegates each file to `upload_markdown()`. That uploader verifies
remote documents, skips identical content, persists asynchronous operations and
waits for `STATE_ACTIVE`. The report is atomically checkpointed before/after
each file and records ACTIVE, new, skipped, failed/unconfirmed and pending counts.
`skipped` includes existing documents and completed/resumed uploads that did not
send a new upload in this run. Authentication/quota rejection halts the batch.

## Rerun and interruption

```powershell
python -m scripts.ingest_knowledge_base --manifest data/processed/articles/manifests/manifest-a3a39592b37143bdb5fee42f907f4777.json --report data/knowledge_base/ingestion-rerun.json
```

Use a separate report filename to retain each run's statistics. All runs share
`data/.file_search_state.json`; the old fixture entry is retained. The ingestion
CLI and fixture test share `.file_search_test.lock`, so they cannot write this
operation state concurrently within one workspace. A crash may leave a stale
lock: remove it only after confirming the old process is no longer running.

Pending operation IDs are resumed by the uploader. An ambiguous `submitting`
marker is deliberately not retried blindly; inspect remote documents/state
before manual recovery. Do not delete the Store, documents or entire state file.
This local lock does not coordinate multiple machines.

## Retrieval and citations

`--verify-query` sends one real Interactions/File Search request about the
offline-playback article, ID `360016376793`, in this dataset. The query result is
saved next to the report as `*-query.json`. It checks that this article was
cited; correctness of the answer must also be reviewed against its Markdown.

SDK file citations can contain an opaque file name and an excerpt rather than a
clickable source URL. `verification.py` resolves an unambiguous ACTIVE file hash
or document identity through the ingestion report to its original Article URL.
`source_contains_article_url` separately records whether the API excerpt itself
contained that URL. Unknown/ambiguous citations remain unresolved; no source URL
is invented. This mapping does not modify documents in Gemini.

The initial 30-article batch only mentioned YouTube in other contexts; it did
not contain a dedicated how-to. A separate supplemental batch has since added
12 real articles, including YouTube (360051014713) and YouTube Playlist
(360059386254). The verified Store now contains 42 real articles plus the retained
synthetic fixture, 43 ACTIVE documents. The original 30-article manifests are
preserved; the commands above remain specific to that initial batch. The batch
function supports other expected counts, but this ingestion CLI defaults to 30.

See [Assistant configuration and CLI screenshot](assistant-configuration.md)
for retrieval over both ingestion catalogs. The screenshot shows Python CLI
using Gemini File Search API, not AI Studio Playground. Current Playground
compatibility remains unconfirmed. The [Daily Job](daily-job.md) pipeline now
exists with mocked integration tests; cloud scheduling is not yet activated.
This documentation update does not rerun ingestion or query Gemini.

## Tests and limits

```powershell
python -m pytest tests/unit/test_ingestion.py tests/unit/test_ingestion_cli.py tests/unit/test_uploader.py tests/unit/test_test_runner.py
```

Offline tests mock SDK calls and block network access. CI never runs live
ingestion or requires Gemini secrets. Runtime reports/state and generated data
are Git ignored. No raw API exceptions are logged; query output redacts the key.

Free Tier availability/quota is project-dependent. Indexing deadlines do not
cancel remote operations, and HTTP request time can extend polling deadlines.
Chunking remains 200 tokens with 20-token overlap; actual chunk counts are not
exposed by the response and are not estimated here.
