"""Thin, read-only HTTP adapter for the existing OptiBot assistant."""

from contextlib import asynccontextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from src.web.rate_limit import ChatRateLimit
from google import genai
from pydantic import BaseModel, ConfigDict, Field
from google.genai import types

from src.assistant.service import ask_assistant, load_catalog
from src.knowledge_base import FileSearchError

ROOT = Path(__file__).resolve().parents[2]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=4000)


class Source(BaseModel):
    title: str | None = None
    url: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Source]


def configured_answerer():
    load_dotenv(ROOT / '.env')
    key = os.getenv('GEMINI_API_KEY', '').strip() or os.getenv('API_KEY', '').strip()
    store = os.getenv('GEMINI_FILE_SEARCH_STORE_NAME', '').strip()
    paths = [Path(p).expanduser() for p in os.getenv(
        'OPTIBOT_CHAT_CATALOGS', str(ROOT / 'data/web/assistant-catalog.json')).split(os.pathsep) if p]
    if not key or key == 'your_gemini_api_key_here':
        raise FileSearchError('Configure the server-side Gemini API key before starting the web app')
    load_catalog(paths, store)  # Fail startup before accepting requests if config/catalog is invalid.

    def answer(question):
        # Reload an atomically refreshed local snapshot; never acquire a production writer lock.
        catalog = load_catalog(paths, store)
        with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=60_000)) as client:
            reply = ask_assistant(client, catalog, question)
        titles = {row['article_url']: row.get('title') for row in catalog['files']}
        return reply, titles
    return answer


def create_app(answerer=None, *, static_dir=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.answerer = answerer or configured_answerer()
        app.state.rate_limit = ChatRateLimit(int(os.getenv('CHAT_RATE_LIMIT', '10')),
                                             int(os.getenv('CHAT_RATE_WINDOW_SECONDS', '60')))
        yield

    app = FastAPI(title='OptiBot demo', lifespan=lifespan)

    @app.middleware('http')
    async def throttle(request, call_next):
        if request.method == 'POST' and request.url.path.rstrip('/') == '/api/chat':
            wait = app.state.rate_limit.retry_after()
            if wait:
                return JSONResponse({'detail': 'Too many chat requests. Please try again later.'},
                                    status_code=429, headers={'Retry-After': str(wait)})
        return await call_next(request)

    @app.get('/api/health')
    def health():
        return {'status': 'ok'}  # Server health only; not a claim about retrieval/indexing.

    @app.post('/api/chat', response_model=ChatResponse)
    def chat(body: ChatRequest):
        try:
            reply, titles = app.state.answerer(body.message)
            # article_urls have already been checked against native file citations by ask_assistant.
            urls = list(dict.fromkeys(reply.article_urls))[:3]
            if any(url not in titles for url in urls):
                raise FileSearchError('Unverified source identity')
            return ChatResponse(answer=reply.answer, citations=[Source(title=titles[url], url=url) for url in urls])
        except Exception as error:
            code = getattr(error, 'code', None)
            if code == 429:
                raise HTTPException(429, 'The assistant is temporarily rate limited. Please try again later.') from None
            raise HTTPException(503, 'The assistant could not complete this request. Please try again.') from None

    dist = Path(static_dir) if static_dir is not None else ROOT / 'frontend/dist'
    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
    return app


app = create_app()
