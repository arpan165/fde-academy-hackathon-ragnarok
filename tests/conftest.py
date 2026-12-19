"""Keep the test suite deterministic and offline."""
import os
import pytest

os.environ.setdefault("UI_ENABLED", "false")  # tests never start the Streamlit child process


# Application tracing is enabled in deployed environments, but tests should not
# upload prompts, responses, or test data to an external observability service.
os.environ["LANGSMITH_TRACING"] = "false"


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.security import ratelimit
    ratelimit.limiter.reset()
    yield
