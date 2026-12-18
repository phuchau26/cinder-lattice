"""Cooperative work deadline and graceful termination for the one-shot job."""

from contextlib import contextmanager
import signal
from threading import current_thread, main_thread
import time

from .errors import CheckpointError


def check_deadline(deadline, *, reserve=0, clock=time.monotonic):
    if deadline is not None and clock() + reserve >= deadline:
        raise CheckpointError('Job execution budget exhausted; checkpoint retained', category='runtime_budget')


@contextmanager
def termination_guard():
    if current_thread() is not main_thread():
        yield
        return
    previous = signal.getsignal(signal.SIGTERM)

    def interrupted(signum, frame):
        raise CheckpointError('Termination requested; stopping synchronization safely', category='interrupted')

    signal.signal(signal.SIGTERM, interrupted)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
