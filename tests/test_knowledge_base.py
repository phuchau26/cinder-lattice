"""Offline behavior tests: no API calls and no real .env access."""

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from google.genai import types

from src.knowledge_base import FileSearchError
from src.knowledge_base.query import query_store
from src.knowledge_base.store_manager import EMBEDDING_MODEL, get_or_create_store
from src.knowledge_base.uploader import upload_markdown


class StoreTests(unittest.TestCase):
    def test_reuses_configured_store_without_creating(self):
        client = Mock()
        client.file_search_stores.get.return_value = Obj(
            name="fileSearchStores/existing", embedding_model=EMBEDDING_MODEL,
        )
        with patch.dict(os.environ, {"GEMINI_FILE_SEARCH_STORE_NAME": "fileSearchStores/existing"}):
            get_or_create_store(client, Path("unused"))
        client.file_search_stores.create.assert_not_called()

    def test_recovers_named_store_and_preserves_secret_bytes(self):
        client = Mock()
        client.file_search_stores.list.return_value = [Obj(
            name="fileSearchStores/recovered", embedding_model=EMBEDDING_MODEL,
            display_name="optibot-mini-clone-file-search-test",
        )]
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"GEMINI_FILE_SEARCH_STORE_NAME": ""}):
            env = Path(directory) / ".env"
            before = b'# comment\r\nGEMINI_API_KEY="fake-unit-test-key"\r\nGEMINI_MODEL=test\r\n'
            env.write_bytes(before)
            get_or_create_store(client, env)
            self.assertTrue(env.read_bytes().startswith(before))
            self.assertIn(b'GEMINI_FILE_SEARCH_STORE_NAME=fileSearchStores/recovered', env.read_bytes())
        client.file_search_stores.create.assert_not_called()

    def test_missing_configured_store_does_not_create_replacement(self):
        client = Mock()
        client.file_search_stores.get.side_effect = RuntimeError("not found")
        with patch.dict(os.environ, {"GEMINI_FILE_SEARCH_STORE_NAME": "fileSearchStores/missing"}):
            with self.assertRaises(RuntimeError):
                get_or_create_store(client, Path("unused"))
        client.file_search_stores.create.assert_not_called()

    def test_creates_with_required_embedding_model(self):
        client = Mock()
        client.file_search_stores.list.return_value = []
        client.file_search_stores.create.return_value = Obj(
            name="fileSearchStores/new", embedding_model=EMBEDDING_MODEL,
        )
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"GEMINI_FILE_SEARCH_STORE_NAME": ""}):
            get_or_create_store(client, Path(directory) / ".env")
        self.assertEqual(client.file_search_stores.create.call_args.kwargs['config']['embedding_model'], EMBEDDING_MODEL)


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "fixture.md"
        self.path.write_text("# Test\nUnique value", encoding="utf-8")
        self.state_path = Path(self.directory.name) / "state.json"
        self.client = Mock()
        self.client.file_search_stores.documents.list.return_value = []
        self.document = Obj(name="fileSearchStores/test/documents/doc", state="STATE_ACTIVE")
        self.client.file_search_stores.documents.get.return_value = self.document

    def operation(self, done=True, error=None):
        return types.UploadToFileSearchStoreOperation(
            name="operations/test", done=done, error=error,
            response={"document_name": self.document.name} if done and not error else None,
        )

    def test_upload_then_reuse_remote_hash(self):
        self.client.file_search_stores.upload_to_file_search_store.return_value = self.operation()
        result = upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        self.assertTrue(result.uploaded)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.document.display_name = f"optibot-sha256-{digest}.md"
        self.document.custom_metadata = []
        self.client.file_search_stores.documents.list.return_value = [self.document]
        result = upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        self.assertFalse(result.uploaded)
        self.assertEqual(self.client.file_search_stores.upload_to_file_search_store.call_count, 1)

    def test_timeout_resumes_without_new_upload(self):
        self.client.file_search_stores.upload_to_file_search_store.return_value = self.operation(done=False)
        with patch('src.knowledge_base.uploader.time.monotonic', side_effect=[0, 2]):
            with self.assertRaisesRegex(FileSearchError, "timeout"):
                upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path, timeout_seconds=1)
        self.client.operations.get.return_value = self.operation()
        with patch('src.knowledge_base.uploader.time.sleep'):
            result = upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        self.assertFalse(result.uploaded)
        self.assertEqual(self.client.file_search_stores.upload_to_file_search_store.call_count, 1)

    def test_operation_error_is_not_success(self):
        self.client.file_search_stores.upload_to_file_search_store.return_value = self.operation(error={"code": 400})
        with self.assertRaisesRegex(FileSearchError, "thất bại"):
            upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)

    def test_ambiguous_upload_is_not_retried(self):
        self.client.file_search_stores.upload_to_file_search_store.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        with self.assertRaisesRegex(FileSearchError, "chưa xác định"):
            upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        self.assertEqual(self.client.file_search_stores.upload_to_file_search_store.call_count, 1)

    def test_waits_until_document_is_active(self):
        self.client.file_search_stores.upload_to_file_search_store.return_value = self.operation()
        self.client.file_search_stores.documents.get.side_effect = [
            Obj(name=self.document.name, state="STATE_PENDING"), self.document,
        ]
        with patch('src.knowledge_base.uploader.time.sleep'):
            result = upload_markdown(self.client, "fileSearchStores/test", self.path, self.state_path)
        self.assertEqual(result.document_name, self.document.name)


class QueryTests(unittest.TestCase):
    def test_model_tool_and_deduplicated_citations(self):
        annotation = Obj(type="file_citation", file_name="fixture.md", source="fixture source")
        client = Mock()
        client.interactions.create.return_value = Obj(output_text="answer", steps=[
            Obj(type="model_output", content=[Obj(type="text", annotations=[annotation, annotation])]),
        ])
        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.5-flash-lite"}):
            result = query_store(client, "fileSearchStores/test", "Question")
        self.assertEqual(len(result.citations), 1)
        args = client.interactions.create.call_args.kwargs
        self.assertEqual(args['model'], 'gemini-3.5-flash-lite')
        self.assertEqual(args['tools'][0]['file_search_store_names'], ['fileSearchStores/test'])


if __name__ == "__main__":
    unittest.main()
