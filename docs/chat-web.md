# Optional OptiBot web demo

React + Vite + TypeScript provides a local chat UI. FastAPI exposes `POST /api/chat` and serves the built frontend. This is a demonstration interface; the existing one-shot Docker/Daily Job entry point is unchanged.

## Local startup

Use Python 3.12, Node.js 24 and an authenticated GitHub CLI (`gh auth status`). From the repository root, using the same Python environment as the existing project:

```powershell
python -m pip install -r requirements-web.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m scripts.prepare_chat_catalog --repository phuchau26/cinder-lattice
python -m uvicorn src.web.app:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The catalog preparation command uses **GET requests only** to download the newest completed Daily Job checkpoint, verifies its SHA-256 and configured Store, and atomically creates a separate, ignored `data/web/assistant-catalog.json`. It never acquires a writer lock, publishes assets, runs ingestion, or calls Gemini. Refresh this snapshot after new ingestion; it is not automatically kept current. A new document missing from the snapshot can cause the existing assistant to refuse an answer.

Keep the existing `.env`: configure `GEMINI_API_KEY` (or fallback `API_KEY`), `GEMINI_MODEL`, and the existing `GEMINI_FILE_SEARCH_STORE_NAME`. Environment variables override `.env`. An optional server-side `OPTIBOT_CHAT_CATALOGS` accepts validated ingestion catalogs separated by the platform path separator (`;` on Windows, `:` on Linux). No API key, Store ID, or Gemini model is sent to the browser. Do not use `VITE_` variables for secrets.

For frontend development, leave FastAPI on port 8000 and run `npm --prefix frontend run dev` in another terminal. Vite proxies `/api` to FastAPI; no CORS setup is needed. Rebuild and restart FastAPI to serve a fresh production bundle.

## Behavior and boundaries

- The API calls the existing `ask_assistant()` and `load_catalog()` directly. The exact assignment system prompt, native File Search retrieval, citation identity validation, five-bullet/three-source bounds, and fail-closed refusal remain in `src/assistant/`; there is no second RAG implementation.
- Source cards contain unique, validated HTTPS OptiSigns article URLs and catalog titles when available. Raw HTML and remote images are not rendered; Markdown links require HTTPS and citation links must match the Help Center article URL pattern. These checks do not guarantee semantic correctness or prevent all hallucinations.
- Conversation display lives only in React memory. Each request is a **single-turn question**; displayed history is not sent to Gemini. New Conversation starts an empty thread; earlier threads can be reopened from actual session history in the sidebar. Refresh loses all threads. Copy includes the original Article URL lines.
- Loading prevents duplicate sends in the same UI; errors can be retried. The server uses a 60-second SDK timeout, with a 90-second browser deadline. Retrying a generation can consume quota, but cannot upload or delete documents.
- This unauthenticated demo is intended for localhost. It has no persistent chat storage, public hosting, authentication, or multi-user abuse controls. API failures expose generic errors, not provider exception text. `/api/health` reports server health only, not retrieval readiness or document counts.

## Verification

```powershell
python -m pip install -r requirements-web-dev.txt
python -m pytest
python -m compileall -q main.py src scripts tests
npm --prefix frontend run build
npm --prefix frontend test
cd frontend
npx playwright install chromium
npm run test:e2e
```

Python tests inject the existing assistant boundary and mock checkpoint downloads. UI unit and Playwright tests mock `/api/chat`; CI requires no Gemini key or production checkpoint. Existing network guards remain enabled (Windows asyncio's internal loopback wakeup pipe is allowed only in the HTTP adapter tests).

**Live evidence, 18 December 2026:** the actual browser → FastAPI → Gemini flow answered “How do I add a YouTube video?” in five bullets with two validated source cards, including [How to Use YouTube with OptiSigns](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns). A chocolate-cake request returned the existing out-of-scope refusal with no sources. Desktop and mobile layout checks passed. The refreshed enterprise layout includes a collapsible session-history sidebar, timestamps, header copy action, and responsive source grid; status describes client request state, not Store availability. These two real calls did not create a Store, upload documents, or write production checkpoints.

![Actual web UI showing the YouTube answer and article citations](screenshots/youtube-answer-web.png)

This is **the Python-backed web interface using Gemini File Search API**, not AI Studio Playground evidence. To repeat the two live checks and replace the screenshot intentionally, start the built app, install the Playwright browser, then run `node scripts/capture-live.mjs` from `frontend/`. This command calls Gemini twice and can consume API quota; it is never run by CI. Local verification JSON stays ignored under `data/web/`.

[CI workflow](../.github/workflows/ci.yml) · [CI runs](https://github.com/phuchau26/cinder-lattice/actions/workflows/ci.yml) · [Daily Job documentation](daily-job.md)

## Response-quality investigation

CLI JSON diagnostics reproduced two shared formatter failures: six valid steps exceeded the five-bullet limit, and a verified URL embedded in a Markdown `Article URL:` label was treated as malformed. In both cases `raw_answer` contained the procedure and native grounding excerpts contained Files/Assets → Apps → YouTube → Name/URL instructions. Parsing and citation identity resolution succeeded; the service replaced the body before the HTTP response reached React.

The shared formatter now combines overflow adjacent, single-line flat steps into the fifth bullet without deleting instructions. It also normalizes a Markdown source label only when its URL and target exactly match a verified native citation. Unknown citations still fail closed; complex nested/code formatting is left unchanged and may still use the link fallback. The exact system prompt is unchanged. No YouTube-specific answer text is generated by this repair.

Verification: both captured real CLI failures replay successfully, 370 offline Python tests pass, and a fresh real web request returns five actionable bullets and two verified Article URLs. The screenshot above was replaced with that actual response. An unrelated cake question still produces the existing refusal without citations. Local raw diagnostics remain ignored under `data/web/`; no Store, document, or Daily Job state was changed.
