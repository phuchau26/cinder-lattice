# Daily Job & incremental sync

## Architecture and state machine

`main.py` is a one-shot entry point, not an HTTP server. It reuses the anonymous
Zendesk client (timeouts, retry/429), discovery pagination sorted by updated_at
descending, article fetcher, BeautifulSoup/markdownify Cleaner, and the resumable
Gemini uploader. Default discovery walks all public `en-us` pages; no list of
42 IDs and no 30-article CLI cap. `--max-pages` (default 1000) is a safety ceiling:
reaching it fails the job instead of silently declaring partial sync complete.
Concurrent edits during pagination can still change a snapshot; the next daily
scan reconciles it. Private/localized articles are out of scope.

For each Article ID, SHA-256 is computed over canonical JSON containing ID,
title, Article URL and raw HTML. A missing active ID is `added`, a changed hash
is `updated`, and an unchanged hash with a confirmed ACTIVE document is `skipped`.
Timestamp-only edits are skipped, so the stored document keeps its last ingested
timestamp until a content/title/URL change. Raw HTML formatting changes count as
updates. The rendered Markdown has a separate SHA-256 for uploader identity.

State holds one `active` and optional `pending` version per ID. The pending
Markdown, old/new identities, phase, uploader operation and submission marker
are checkpointed before mutations. New documents must be ACTIVE before old
documents can be deleted (`documents.delete(..., config={"force": True})`).
Only the tracked superseded version is removed, never unrelated docs/fixture.
The old delete must then be confirmed by GET returning 404. A delete failure
keeps cleanup pending and fails the job. Resume checks the new ACTIVE state
again and retries cleanup without another upload; deletion returning 404 is
idempotent. Confirmed retired uploader identities are removed from operation
state so a future content reversion can be uploaded legitimately.

**No atomic swap:** old/new can briefly coexist, or coexist longer if cleanup
fails. The job does not claim success in that condition. The local exported
`data/daily/assistant-catalog.json` excludes a pending Article so Assistant fails
closed on its citations; use this catalog instead of obsolete ingestion reports.
External clients querying the Store directly are not protected by that local
catalog. A strict zero-overlap requirement needs query-time version filtering
or a blue/green Store design; neither is claimed here.

Unchanged docs are not uploaded; each skipped document is checked ACTIVE.
Missing/404 source articles are failed/preserved, not automatically deleted.
There is no unpublish/removal policy. Indexing failure never promotes pending
state to active. An ambiguous submitting marker is not blindly retried: the
uploader first checks server-side hash identity, otherwise fails for inspection.
Safe reads and idempotent deletes retry transient failures; POST uploads do not.
Quota/auth rejection halts the batch. No Store creation or Billing changes.

## Local setup and existing 42-article bootstrap

Install `requirements.txt`, keep `.env` intact and configure an existing Store.
`GEMINI_API_KEY` takes precedence, with `API_KEY` as fallback. Daily Job uses
File Search indexing, not the generation model; `GEMINI_MODEL` is for Assistant.

Bootstrap the current corpus **offline**, once, without reuploading:

```powershell
$base = 'data/knowledge_base/ingestion-rerun.json'
$extra = 'data/knowledge_base/supplemental-12-20261218T014035Z-d5b461be/rerun.json'
python main.py --bootstrap-catalog $base --bootstrap-catalog $extra
```

This follows the reports to Cleaner manifests and raw Article JSON, verifies
Markdown hashes and exact raw-to-Markdown rendering, then adopts existing doc
identities. It refuses to overwrite state. Offline adoption of all 42 existing
articles was verified locally; it is based on the earlier verified ingestion,
not a new remote inventory check. The real run rechecks ACTIVE documents.
State/runtime files are Git ignored. A fresh clone needs the existing local
datasets/reports or a durable bootstrap; it cannot infer Article identity from
opaque remote file names alone. Never delete state to force a rerun.

For a configured Store with **zero documents only**, `python main.py
--initialize-empty` explicitly initializes state and starts sync. It refuses
nonempty Stores, including the current 43-document Store.

Run/retry the job (real Help Center/Gemini requests):

```powershell
python main.py
python main.py --state-dir data/daily --report-dir data/daily-reports --page-size 100 --timeout 180
python -m scripts.ask_assistant --catalog data/daily/assistant-catalog.json --question 'How do I add a YouTube video?'
```

`sync.json` is the Article manifest, `uploads.json` the resumable SDK operation
state. Reports are immutable per execution in `data/daily-reports/<id>.json`.
They include UTC timestamps, duration, discovered/added/updated/skipped/failed,
resumed count, per-article upload/indexing/cleanup information and sanitized
error type/code. `success=false` or startup failure exits 1, success exits 0.
Reports may have fewer processed than discovered articles after quota/fatal
failure. Exception payloads and keys are never logged. A fatal discovery error
is recorded separately from per-article failure counts.

## Docker

```powershell
docker build -t optibot-daily .
$runtime = (Resolve-Path data/daily).Path
New-Item -ItemType Directory -Force data/daily-reports | Out-Null
$reports = (Resolve-Path data/daily-reports).Path
docker run --rm --env-file .env -v "${runtime}:/app/data/daily" -v "${reports}:/app/data/daily-reports" optibot-daily
```

Bootstrap before mounting runtime state. The image installs requirements and
runs `python main.py` once; process exit code propagates directly. Dockerfile
copies only source/scripts/requirements/main; `.dockerignore` additionally uses
an allowlist. `.env`, Git history, screenshots, generated data, state and logs
are excluded. `--env-file` injects secrets at runtime, never into image layers.
For a shell environment instead, pass `-e API_KEY` (or `-e GEMINI_API_KEY`) and
`-e GEMINI_FILE_SEARCH_STORE_NAME` after setting those variables securely.

## Durable cloud state and activation

The [scheduled workflow](../.github/workflows/daily-job.yml) builds/runs Docker
on a standard Ubuntu GitHub-hosted runner, with shared concurrency group
`optibot-daily-sync` and no cancel-in-progress. Local runs have a filesystem lock.
Cooperating Release writers additionally take an exclusive asset named
`checkpoint-writer-lock.json`. GitHub's unique asset-name constraint selects one
owner atomically; a competing writer fails closed. The lock spans load through
publication/pruning, with no expiry/automatic stealing. Clients must use the
context manager; normal exit releases only the owned asset ID. A closed client
cannot later overwrite newer state. Workflow concurrency and the local lock
remain enabled. Older clients/ingestion tools that ignore this lock must not
write the same Store concurrently.

Ephemeral runners restore state from the `optibot-daily-state` GitHub Release.
Each critical checkpoint synchronously uploads one checksum-named JSON asset
containing sync and uploader state together, including pending Markdown. Daily
Job coalesces local-only phase/poll/completion changes: a new upload requires
three remote publications (combined pending+submitting, operation ID, final ACTIVE
commit); an update adds a checkpoint before old-document deletion. The new doc
is rechecked ACTIVE after that checkpoint's potentially long quota wait. A skipped
article has zero remote writes. Standalone uploader behavior is unchanged.
An upload/submitting marker must be durably acknowledged before the Gemini
POST is sent. The operation ID is saved as soon as available; a crash between
POST and checkpoint is recovered through remote SHA-256 identity, or stops on
an ambiguous marker. Reads verify checksum and fail closed on missing/corrupt
latest state; there is no silent fallback to an empty or older snapshot.

Every replacement is downloaded and SHA-256/size verified before it is committed
or any older checkpoint is deleted. An ambiguous POST response is reconciled by
the same asset name/content; retries keep that exact name, so a lost response
cannot create a second asset for that attempt. Missing/corrupt readback fails
closed and preserves older checkpoints. Load before write is mandatory.

The asset inventory is cached under the exclusive writer lock. Pruning is
batched every 20 publications, retaining the newest three snapshots after a
successful prune; additional snapshots remain between batches. A prune failure
is reported and retried, not silently ignored, and the verified replacement
remains intact. No source state is committed to Git.
Release assets survive runner cleanup and Actions artifact expiration, but
deleting the release/assets or losing GitHub access still requires recovery.
Published assets in a public repository are public: this adapter accepts only
the public article/version metadata and rejects configured credentials. It is
not a backend for private customer content. A failed remote write stops further
mutations; local checkpoint remains available. Many checkpoints/read calls can
hit GitHub API rate limits. Writes (POST/DELETE) are paced at least 10 seconds
apart. Exponential backoff uses jitter, Retry-After seconds or HTTP dates, and
primary rate-limit reset timestamps. A successful response showing remaining=0
also defers the next request until reset. Secondary limits without Retry-After
wait at least a minute. There are five attempts and a bounded 3700-second wait
budget per request; if a server-directed wait exceeds that budget, stop instead
of retrying early. Slow quota waits can extend the job until the workflow timeout.

403/429 with remaining=0 is a primary limit; 429 or secondary/abuse messages or
Retry-After identify secondary throttling. Other 401/403 errors are permanent,
5xx and transport timeouts/connection failures are transient, and TLS errors are
permanent. Diagnostic JSON/logs retain original exception type, HTTP status,
sanitized message, method/endpoint and an allowlist: Retry-After, rate-limit
limit/remaining/reset/resource/used, Date and X-GitHub-Request-Id. Authorization,
cookies, arbitrary headers, query strings and configured/pattern-matched keys
are excluded/redacted. Python exception chaining preserves the original cause.
The job report includes `checkpoint_error`; finalization/lock-release failure
updates the original report to success=false rather than leaving a success claim.

The production workflow is already on main and has run. The following setup
steps are for a **new installation only**; do not republish/bootstrap or change
Secrets/enabled flags to recover the current production job:

1. Put the workflow on the default branch via your reviewed PR. Both scheduled
   and manual workflow discovery require it there; pushing this feature branch
   alone does **not** activate a daily deployment.
2. In Settings → Secrets and variables → Actions, create secret
   `GEMINI_API_KEY` **or** `API_KEY`; set variables
   `GEMINI_FILE_SEARCH_STORE_NAME` to the current Store and optionally
   `GEMINI_MODEL=gemini-3.5-flash-lite`. Never paste keys into workflow YAML.
   The workflow uses its scoped `GITHUB_TOKEN` with `contents: write` solely
   for release checkpoint persistence, and no checkout credentials persist.
3. Publish the offline bootstrap once. Authenticate `gh` to this repo, then:

   ```powershell
   $env:GH_TOKEN = gh auth token
   python -m scripts.publish_daily_state --repository phuchau26/cinder-lattice
   Remove-Item Env:GH_TOKEN
   ```

   This explicitly creates the checkpoint release/initial asset, makes no Gemini
   request and refuses to replace an existing bootstrap. Keep backups of local
   state; do not initialize it again if remote persistence becomes unavailable.
4. Set repository variable `DAILY_JOB_ENABLED=true` when ready to permit real
   crawling/indexing. In Actions → **Daily Help Center sync** → Run workflow,
   check `confirm_live_sync` to run manually. Leaving it false does not sync.
5. Schedule is `0 1 * * *`: **08:00 Asia/Ho_Chi_Minh**, UTC+7. GitHub schedules
   can be delayed and inactive public repositories can have schedules disabled;
   this is best-effort daily execution, not an exact-time SLA.

[Workflow source](https://github.com/phuchau26/cinder-lattice/blob/feat/daily-job/.github/workflows/daily-job.yml),
[daily runs/logs/artifacts](https://github.com/phuchau26/cinder-lattice/actions/workflows/daily-job.yml),
[all Actions runs](https://github.com/phuchau26/cinder-lattice/actions).
Open a run → `daily-sync` for logs; the run summary has a
`daily-job-report-<run_id>-<attempt>` artifact (14-day retention), uploaded even
after normal job failure. Forced termination before report finalization can
leave a partial report; critical remote checkpoints are independent of artifact
upload. See the failed-run diagnosis and recovery below.

Standard hosted runners in public repos are free; private-repo compute and
artifact storage have allowances. Verify account usage and keep reports small,
retention 14 days, and paid spending disabled. Gemini Free Tier quotas are
separate; full Help Center indexing may halt on quota and resume later. No
unconditional promise of zero cost for every GitHub plan is made. See
[Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions),
[schedule/dispatch events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows),
[Release assets](https://docs.github.com/en/rest/releases/assets), and
[Gemini Documents API](https://ai.google.dev/api/file-search/documents).

This is a public-cloud batch container approach. If the rubric instead requires
a continuously deployed HTTP service, GitHub Actions does not supply that.
A Cloud Run Job plus Cloud Scheduler and durable object storage is an alternative
requiring separate account/quota/cost review; no paid resources were created.

## Verification and limits

```powershell
python -m pytest
python -m compileall -q main.py src scripts tests
python tests/docker_smoke.py
```

Offline integration exercises real discovery/fetch, conversion, uploader and
state against mocked HTTP/Gemini: added → skipped → updated → failure; operation
recovery, ambiguous submission, cleanup retry, deletion verification, reversion,
paginated discovery/dedup, durable remote restore/checksum and CLI API_KEY alias.
Example simulated reports (not live OptiSigns sync counts):

| Run | added | updated | skipped | failed | exit |
|---|---:|---:|---:|---:|---:|
| First | 1 | 0 | 0 | 0 | 0 |
| Same content | 0 | 0 | 1 | 0 | 0 |
| Changed content | 0 | 1 | 0 | 0 | 0 |
| Upload failure | 0 | 0 | 0 | 1 | 1 |

CI builds the actual Docker image and runs `tests/docker_smoke.py` inside it
with `--network none`; it also checks help/missing-config exit codes and that
injected `.env`/generated-data canaries were excluded from the image. Local
Docker build could not run because the Docker Desktop Linux daemon was absent;
the smoke script itself passed on local Python. Consult the current CI run for
container build/run results. No live Zendesk/Gemini request, document deletion, production checkpoint write,
Secret change or workflow dispatch is performed by the checkpoint fix. Live
recovery of this fix and Free Tier capacity for the full Help Center remain
unverified. AI Studio Playground compatibility also remains unverified.


## Incident 50223919545 and safe resume

[Failed production run](https://github.com/phuchau26/cinder-lattice/actions/runs/50223919545):
399 discovered, 156 added, 36 skipped, one failed, 206 not reached. The failure
was the second pending-state checkpoint for Article 4414539282067, before
Gemini submission. The old State wrapper discarded the original GitHub/network
exception; the precise historical HTTP cause cannot be recovered. Rate limiting
remains a hypothesis, not a confirmed cause.

The inspected Release asset 899465245 has SHA-256
`39bd7f59722c4abc03652563a3464f9b059de69cdc96a64ccf1cd8845854b2a4`.
It contains 198 active article records (42 original + 156 new), one pending
Article with intact Markdown, and 156 active uploader records; no pending
operation/cleanup. Prior read-only inspection confirmed 199 ACTIVE Gemini docs,
including the fixture. These are previous inspection results, not new live
Gemini checks during development of the fix.

A generated mock checkpoint with this shape exercises all 399 discovered IDs:
198 skip, 201 add (the pending article + 200 unseen), one resumed, no duplicate
uploads of the 156 already indexed documents, no Gemini deletes. The remaining
206 originally unprocessed included six original articles; therefore it does
not mean 206 additional uploads. Another test resumes an actual stored SDK
operation while document listing is empty. Failed final persistence reports a
failure; resume reconciles the existing ACTIVE document without resubmission.

After reviewing/merging the fix, confirm the production checkpoint is still the
expected latest asset and no live job/writer lock is active. Dispatch a **new**
run from the fixed main, preserving the remote state:

```bash
gh workflow run daily-job.yml --repo phuchau26/cinder-lattice --ref main -f confirm_live_sync=true
gh run list --repo phuchau26/cinder-lattice --workflow daily-job.yml --limit 3
```

Do not use `gh run rerun 50223919545` to apply the fix: GitHub reruns reuse the
[original SHA/ref](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs).
Do not run default local `python main.py` against the stale 42-article local
bootstrap, initialize an empty Store, republish bootstrap, or delete checkpoints.
The workflow restores the latest Release checkpoint using `github-release`.

A hard kill can leave `checkpoint-writer-lock.json`. There is deliberately no
automatic expiry: inspect its owner/run_id and confirm that run/process has ended
before an operator removes **only that lock asset**. Never remove a lock held by
a live writer or remove checkpoint assets to bypass an error. No stale-lock
removal is part of this development task.


## Pre-merge runtime and usage review

Review of d903742 found that a 20-item prune (200+ seconds at the configured
write pace) could exhaust the uploader's 180-second indexing timer before it
polled Gemini. Indexing now excludes time spent waiting for GitHub checkpoints;
a separate work deadline still bounds the overall job.

A fake-clock run of the actual Release backend with the four retained production
snapshots and 201 uploads makes 603 checkpoint POSTs, 601 snapshot DELETEs and
one final lock DELETE (plus one initial lock POST). Pruning remains batched,
all writes stay 10 seconds apart, and replacement readbacks are verified.

| Per-article ACTIVE wait after operation checkpoint | Simulated processing time | Peak GitHub REST calls/hour |
|---|---:|---:|
| 10 seconds | 200.8 minutes | 540 |
| 30 seconds | 267.8 minutes | 408 |
| 60 seconds | 368.3 minutes | 299 |

These are no-error timing models, not live measurements or completion promises.
Allow roughly **3.5–4.75 hours** for normal 10–30 second indexing plus network,
discovery and skipped-document reads. A minute of indexing per document already
exceeds the existing 330-minute workflow job timeout. The 180-second per-file
indexing ceiling does not imply all 201 can fit in one execution. Throttling,
source changes or additional updates can extend the work further.

The workflow therefore passes `--max-duration 18000` (300-minute work budget),
with a 315-minute Docker step and the existing 330-minute job limit. Admission
stops with a six-minute reserve before another Article; deferred counts and
success=false make partial completion explicit. Checkpoint waits/requests and
indexing polls check the work deadline, while lock cleanup gets a separate
120-second bounded reserve. HTTP timeouts shrink near the deadline. Build and
artifact steps have 10- and 3-minute caps. This reserves room for report upload
instead of relying on the Actions hard timeout to stop the container.

Docker runs with init/signal forwarding and a stop trap. Python handles SIGTERM
by unwinding resource contexts and attempting owned-lock release. The container
receives GITHUB_RUN_ID/ATTEMPT, which are recorded in the lock for recovery.
A normal acknowledged lock POST is owned before checksum readback, so a readback
failure can release that lock. Hard kills, a dead runner, exhausted GitHub quota
or revoked authorization can still prevent cleanup. No lock is automatically
stolen or expired. Check the recorded Actions run/attempt and ensure all writers
have stopped before manually removing only the stale lock asset. Never remove
snapshots or bootstrap to work around a stale lock.

A deadline/cancellation between the submitting checkpoint and Gemini submission
can leave an ambiguous submitting marker; hash reconciliation is attempted, and
absence of a confirmed document fails closed for inspection. No blind retry is
introduced to hide this cross-service ambiguity.

The no-error model stays below the documented 1000 REST requests/hour repository
budget and roughly 360 content writes/hour versus the general 500/hour ceiling.
Retries and other consumers can still trigger limits; headers/backoff remain
necessary. The repository is public and uses standard Ubuntu runners, whose
compute is free. A 3.5–4.75 hour run still occupies a runner for about 210–285
minutes; private repositories would consume their plan's allowance. Reports keep
14-day retention and share artifact storage quotas; no paid spending or quota
settings are changed. See [runner limits](https://docs.github.com/en/actions/reference/limits),
[Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
and [REST rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api).
