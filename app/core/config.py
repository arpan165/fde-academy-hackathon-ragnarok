"""Settings: paths, scenario date and app/.env loading. A variable already set in the environment wins."""
import datetime as dt
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = APP_DIR.parent

_ENV = APP_DIR / ".env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8-sig").splitlines():
        _key, _eq, _val = _line.strip().partition("=")
        if _eq and not _key.startswith("#") and _val.strip():
            os.environ.setdefault(_key.strip(), _val.strip())

DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT_DIR / "data"))
DOCS_DIR = DATA_DIR / "documents"
DB_PATH = DATA_DIR / "database" / "lanesure_claims.db"
CACHE_DIR = Path(os.environ.get("CACHE_DIR", ROOT_DIR / ".cache"))

# DATA.md: "The scenario date is 18 December 2026. Treat 'today' in any question as that date."
TODAY = dt.date.fromisoformat(os.environ.get("SCENARIO_TODAY", "2026-12-18"))

ROLES = ("customer", "claims_executive", "claims_manager")
