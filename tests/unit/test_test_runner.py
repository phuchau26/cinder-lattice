"""Lock lifecycle only; the live integration runner is never executed."""

import pytest

from scripts.test_file_search import single_run
from src.knowledge_base import FileSearchError


def test_lock_exists_inside_context_and_is_removed_afterwards(tmp_path):
    lock = tmp_path / "test.lock"

    with single_run(lock):
        assert lock.is_file()
        assert lock.read_bytes() == b""

    assert not lock.exists()


def test_concurrent_run_is_rejected_without_removing_owners_lock(tmp_path):
    lock = tmp_path / "test.lock"

    with single_run(lock):
        with pytest.raises(FileSearchError, match="đang chạy"):
            with single_run(lock):
                pytest.fail("A second owner must not acquire the lock")
        assert lock.exists()

    assert not lock.exists()


def test_existing_lock_content_is_preserved(tmp_path):
    lock = tmp_path / "test.lock"
    lock.write_bytes(b"owned by another process")

    with pytest.raises(FileSearchError):
        with single_run(lock):
            pytest.fail("Existing lock must not be overwritten")

    assert lock.read_bytes() == b"owned by another process"


def test_lock_is_cleaned_when_body_raises_and_can_be_acquired_again(tmp_path):
    lock = tmp_path / "test.lock"
    error = RuntimeError("simulated failure")

    with pytest.raises(RuntimeError) as caught:
        with single_run(lock):
            raise error

    assert caught.value is error
    assert not lock.exists()
    with single_run(lock):
        assert lock.exists()
    assert not lock.exists()
