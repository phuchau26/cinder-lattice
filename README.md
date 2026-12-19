# OptiBot — OptiSigns support assistant

Python Help Center crawler → HTML/Markdown cleaner → incremental Gemini File Search ingestion → grounded OptiBot assistant. React/FastAPI provides an optional demonstration UI; Docker Daily Job runs once and exits.

**Public demo:** https://cinder-lattice.duckdns.org — Azure VM, Japan East (deployment reported by owner). HTTPS certificate and Basic Auth challenge verified; request demo credentials privately. Do not publish passwords/API keys. **Submission branch:** `chore/azure-vm-deployment-readiness`; newer fixes are not all merged into `main`.

## Run locally

Python 3.12, Node 24; preserve any existing `.env`:

```bash
python -m pip install -r requirements-web.txt
# Copy .env.sample to .env ONLY if .env does not already exist; fill existing key/Store/model.
npm --prefix frontend ci && npm --prefix frontend run build
python -m scripts.prepare_chat_catalog
python -m uvicorn src.web.app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Configure `GEMINI_API_KEY` (or `API_KEY`), `GEMINI_MODEL` and the existing `GEMINI_FILE_SEARCH_STORE_NAME`. Catalog preparation requires authenticated GitHub CLI and downloads a read-only checkpoint snapshot; it never creates a Store or uploads documents. Clones contain no secrets/generated datasets. See [web setup](docs/chat-web.md) and [VM checklist](docs/azure-vm-checklist.md).

## Assessment evidence

- Assistant: [exact mandatory prompt](src/assistant/config.py), [real YouTube web screenshot](docs/screenshots/youtube-answer-web.png), [real CLI screenshot](docs/screenshots/youtube-answer-cli.png), [recorded answer and citations](docs/evidence/assistant-web-verification.json). Five actionable bullets, two verified Article URLs; historical real API evidence, **not AI Studio Playground**. Existing out-of-scope test refused an unrelated question.
- Daily Job: [workflow](.github/workflows/daily-job.yml), [successful genuine scheduled run](https://github.com/phuchau26/cinder-lattice/actions/runs/50451855533) with downloadable report artifact: 399 discovered/skipped, 0 failed/deferred. [Evidence](docs/evidence/daily-scheduled-run.json). Cron 01:00 UTC / 08:00 Vietnam; observed run was delayed to 06:00 UTC. [Successful manual recovery](https://github.com/phuchau26/cinder-lattice/actions/runs/50248899757) is separately labelled. SHA-256 change detection, idempotent upload and durable Release checkpoints support resume.
- Tests: `python -m pip install -r requirements-web-dev.txt`, `python -m pytest`, `npm --prefix frontend test`, `npm --prefix frontend run test:e2e`. [CI runs](https://github.com/phuchau26/cinder-lattice/actions/workflows/ci.yml); [final audit](docs/final-submission-audit.md) distinguishes local, cloud and unverified results.

**Limitations:** AI Studio existing-Store binding and original rubric completion remain unverified; alternative screenshots require reviewer acceptance. Public deployment is not security-certified: remaining HIGH findings, limiter reset on restart and no persistent conversation context. [Security findings](docs/deployment-security-scan.md). Candidate image changes are not deployed; no scheduler migration or Store reset.
