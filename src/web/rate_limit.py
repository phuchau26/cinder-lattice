"""Small process-wide sliding-window quota guard for the single-worker demo."""
from collections import deque
import math
from threading import Lock
import time


class ChatRateLimit:
    def __init__(self, limit=10, window=60, clock=time.monotonic):
        if limit < 1 or window < 1:
            raise ValueError('Chat rate limits must be positive')
        self.limit, self.window, self.clock = limit, window, clock
        self.requests = deque()
        self.lock = Lock()

    def retry_after(self):
        with self.lock:
            now = self.clock()
            while self.requests and self.requests[0] <= now - self.window:
                self.requests.popleft()
            if len(self.requests) >= self.limit:
                return max(1, math.ceil(self.window - (now - self.requests[0])))
            self.requests.append(now)
            return 0
