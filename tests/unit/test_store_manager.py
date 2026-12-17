"""Store lifecycle and .env persistence without remote calls."""

import os
from types import SimpleNamespace

from dotenv import load_dotenv
from google.genai import errors
import pytest

from src.knowledge_base import FileSearchError
from src.knowledge_base.store_manager import (
    DISPLAY_NAME,
    EMBEDDING_MODEL,
    STORE_VARIABLE,
    _persist_store_name,
    get_or_create_store,
)

STORE_NAME = "fileSearchStores/unit-store"


def store(name=STORE_NAME, embedding=EMBEDDING_MODEL, display=DISPLAY_NAME):
    return SimpleNamespace(name=name, embedding_model=embedding, display_name=display)


def test_creates_store_and_persists_id(client, tmp_path):
    expected = store()
    client.file_search_stores.create.return_value = expected
    env = tmp_path / ".env"

    assert get_or_create_store(client, env) is expected

    client.file_search_stores.create.assert_called_once_with(config={
        "display_name": DISPLAY_NAME, "embedding_model": EMBEDDING_MODEL,
    })
    assert env.read_bytes() == f"{STORE_VARIABLE}={STORE_NAME}\n".encode()
    assert os.environ[STORE_VARIABLE] == STORE_NAME


def test_reuses_id_loaded_from_temporary_env(client, tmp_path):
    env = tmp_path / ".env"
    content = f"{STORE_VARIABLE}={STORE_NAME}\nOTHER=value\n"
    env.write_text(content, encoding="utf-8")
    load_dotenv(env)
    expected = store()
    client.file_search_stores.get.return_value = expected

    assert get_or_create_store(client, env) is expected

    client.file_search_stores.get.assert_called_once_with(name=STORE_NAME)
    client.file_search_stores.list.assert_not_called()
    client.file_search_stores.create.assert_not_called()
    assert env.read_text(encoding="utf-8") == content


def test_recovers_named_store_before_creating(client, tmp_path):
    expected = store()
    client.file_search_stores.list.return_value = [store(display="unrelated"), expected]

    assert get_or_create_store(client, tmp_path / ".env") is expected

    client.file_search_stores.create.assert_not_called()
    assert os.environ[STORE_VARIABLE] == STORE_NAME


def test_missing_configured_store_propagates_without_replacement(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_VARIABLE, STORE_NAME)
    error = RuntimeError("simulated not found")
    client.file_search_stores.get.side_effect = error

    with pytest.raises(RuntimeError) as caught:
        get_or_create_store(client, tmp_path / ".env")

    assert caught.value is error
    client.file_search_stores.create.assert_not_called()


def test_invalid_configured_id_propagates_api_error_without_replacing_store(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_VARIABLE, "invalid-store-id")
    error = errors.ClientError(400, {"error": {"message": "Invalid store name"}})
    client.file_search_stores.get.side_effect = error

    with pytest.raises(errors.ClientError) as caught:
        get_or_create_store(client, tmp_path / ".env")

    assert caught.value.code == 400
    client.file_search_stores.get.assert_called_once_with(name="invalid-store-id")
    client.file_search_stores.create.assert_not_called()
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("configured", [False, True])
def test_rejects_wrong_embedding_without_replacement(client, tmp_path, monkeypatch, configured):
    wrong = store(embedding="models/other-embedding")
    if configured:
        monkeypatch.setenv(STORE_VARIABLE, STORE_NAME)
        client.file_search_stores.get.return_value = wrong
    else:
        client.file_search_stores.list.return_value = [wrong]

    with pytest.raises(FileSearchError, match="embedding"):
        get_or_create_store(client, tmp_path / ".env")

    client.file_search_stores.create.assert_not_called()
    assert not (tmp_path / ".env").exists()


def test_rejects_multiple_stores_with_same_display_name(client, tmp_path):
    client.file_search_stores.list.return_value = [store(), store(name="fileSearchStores/other")]

    with pytest.raises(FileSearchError, match="nhiều store"):
        get_or_create_store(client, tmp_path / ".env")

    client.file_search_stores.create.assert_not_called()
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("name", ["", "bad-id", "fileSearchStores/", "fileSearchStores/a/b", "fileSearchStores/a\nOTHER=bad"])
def test_rejects_invalid_persisted_store_id_without_writing(tmp_path, name):
    env = tmp_path / ".env"
    before = b"OTHER=preserved\n"
    env.write_bytes(before)

    with pytest.raises(FileSearchError, match="định dạng"):
        _persist_store_name(env, name)

    assert env.read_bytes() == before
    assert STORE_VARIABLE not in os.environ


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
@pytest.mark.parametrize("existing", [False, True])
def test_persistence_preserves_other_bytes_and_environment(tmp_path, monkeypatch, newline, existing):
    monkeypatch.setenv("OTHER", "process-value")
    env = tmp_path / ".env"
    prefix = newline.join([b"# comment", b'OTHER="file value"', b"UNICODE=caf\xc3\xa9"]) + newline
    suffix = b"TAIL=unchanged" + newline
    old_line = b"export GEMINI_FILE_SEARCH_STORE_NAME = old" + newline if existing else b""
    before = prefix + old_line + suffix
    env.write_bytes(before)

    _persist_store_name(env, STORE_NAME)

    line = f"{STORE_VARIABLE}={STORE_NAME}".encode() + newline
    expected = prefix + line + suffix if existing else before + line
    assert env.read_bytes() == expected
    assert os.environ["OTHER"] == "process-value"
    assert os.environ[STORE_VARIABLE] == STORE_NAME


def test_persistence_appends_newline_when_original_has_none(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes(b"OTHER=unchanged")

    _persist_store_name(env, STORE_NAME)

    assert env.read_bytes() == b"OTHER=unchanged\n" + f"{STORE_VARIABLE}={STORE_NAME}\n".encode()
