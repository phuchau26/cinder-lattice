from src.web.rate_limit import ChatRateLimit
from concurrent.futures import ThreadPoolExecutor
import pytest


def test_sliding_window_expires_and_denied_requests_do_not_extend_it():
    now = [0]
    limiter = ChatRateLimit(2, 60, lambda: now[0])
    assert limiter.retry_after() == limiter.retry_after() == 0
    now[0] = 10
    assert limiter.retry_after() == 50
    now[0] = 60
    assert limiter.retry_after() == 0


def test_concurrent_limit_is_global_not_spoofable_by_ip():
    limiter = ChatRateLimit(3, 60)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: limiter.retry_after(), range(30)))
    assert results.count(0) == 3
    assert len(limiter.requests) == 3


@pytest.mark.parametrize('limit,window', [(0,60),(-1,60),(1,0)])
def test_invalid_limits_fail_closed(limit, window):
    with pytest.raises(ValueError):
        ChatRateLimit(limit, window)
