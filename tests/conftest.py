import pytest


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.security import ratelimit
    ratelimit.limiter.reset()
    yield
