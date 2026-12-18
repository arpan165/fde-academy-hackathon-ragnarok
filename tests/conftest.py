"""Keep the test suite deterministic and offline."""
import os


# Application tracing is enabled in deployed environments, but tests should not
# upload prompts, responses, or test data to an external observability service.
os.environ["LANGSMITH_TRACING"] = "false"
