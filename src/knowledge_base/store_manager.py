"""Create once and reuse a Gemini File Search store."""

import logging
import os
from pathlib import Path
import re

from google import genai

from . import FileSearchError

LOGGER = logging.getLogger(__name__)
STORE_VARIABLE = "GEMINI_FILE_SEARCH_STORE_NAME"
EMBEDDING_MODEL = "models/gemini-embedding-2"
DISPLAY_NAME = "optibot-mini-clone-file-search-test"


def _persist_store_name(env_path: Path, name: str) -> None:
    """Change only the store variable; preserve every other .env byte."""
    if not re.fullmatch(r"fileSearchStores/[A-Za-z0-9_-]+", name):
        raise FileSearchError("Store ID trả về không đúng định dạng.")
    content = env_path.read_bytes() if env_path.exists() else b""
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    line = f"{STORE_VARIABLE}={name}".encode()
    pattern = rb"(?m)^(?:export[ \t]+)?GEMINI_FILE_SEARCH_STORE_NAME[ \t]*=[^\r\n]*"
    if re.search(pattern, content):
        content = re.sub(pattern, lambda match: line, content)
    else:
        content += (newline if content and not content.endswith(b"\n") else b"")
        content += line + newline
    env_path.write_bytes(content)
    os.environ[STORE_VARIABLE] = name


def get_or_create_store(client: genai.Client, env_path: Path):
    """Caller must serialize runs. Never replace a missing/incompatible configured store."""
    name = os.getenv(STORE_VARIABLE, "").strip()
    if name:
        store = client.file_search_stores.get(name=name)
    else:
        # Recover after creation succeeded but persistence was interrupted.
        matches = [store for store in client.file_search_stores.list()
                   if store.display_name == DISPLAY_NAME]
        if len(matches) > 1:
            raise FileSearchError("Có nhiều store test cùng tên; hãy cấu hình Store ID cụ thể.")
        store = matches[0] if matches else client.file_search_stores.create(
            config={"display_name": DISPLAY_NAME, "embedding_model": EMBEDDING_MODEL}
        )
    LOGGER.info("Store ID: %s", store.name)
    if store.embedding_model != EMBEDDING_MODEL:
        raise FileSearchError("Store hiện tại không dùng models/gemini-embedding-2; không tạo store thay thế.")
    if not name:
        _persist_store_name(env_path, store.name)
    return store
