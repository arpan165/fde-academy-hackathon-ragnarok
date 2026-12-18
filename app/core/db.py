"""Read-only SQLite access. Only parameterised SELECTs written in code; nothing from the LLM reaches SQL."""
import sqlite3
import threading

from app.core.config import DB_PATH

_local = threading.local()


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA query_only = ON")
        _local.conn = c
    return c


def rows(sql: str, params: tuple = ()) -> list[dict]:
    assert sql.lstrip().upper().startswith("SELECT"), "read-only: SELECT only"
    return [dict(r) for r in conn().execute(sql, params).fetchall()]


def one(sql: str, params: tuple = ()) -> dict | None:
    r = rows(sql, params)
    return r[0] if r else None
