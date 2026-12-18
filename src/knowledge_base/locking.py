"""Shared local lock for tools writing the File Search operation state."""

from contextlib import contextmanager
import os
from pathlib import Path

from . import FileSearchError


@contextmanager
def single_run(path: Path):
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise FileSearchError("Một test khác đang chạy; nếu đã crash, kiểm tra rồi xóa file lock.") from None
    try:
        os.close(descriptor)
        yield
    finally:
        path.unlink()
