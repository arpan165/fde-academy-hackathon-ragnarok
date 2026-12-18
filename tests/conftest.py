import os

import pytest

os.environ.setdefault("UI_ENABLED", "false")  # tests never start the Streamlit child process


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.security import ratelimit
    ratelimit.limiter.reset()
    yield
