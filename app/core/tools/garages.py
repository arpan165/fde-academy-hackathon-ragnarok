"""get_garage_status(garage, date): the 1 November 2026 network list, replayed forward and backward with the
dated suspend / reinstate / join events and corrections in the weekly bulletins."""
import datetime as dt
import functools
import re

import openpyxl

from app.core import db
from app.core.auth import AuthContext
from app.core.config import DOCS_DIR, TODAY
from app.core.tools.base import NotFound, ToolResult

LIST_FILE = "07_Network_Garages_as_of_2026-11-01.xlsx"
LIST_DATE = dt.date(2026, 11, 1)
_D = r"(\d{1,2} [A-Z][a-z]+ \d{4})"
EVENT = re.compile(r"From " + _D + r", garage (G-\d{3}) .*?(is suspended|is back in the cashless network|has joined the cashless network|is reinstated)")
CORRECTION = re.compile(r"garage (G-\d{3}) .*?returned to the cashless network from " + _D + r", not " + _D)


def _d(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%d %B %Y").date()


@functools.lru_cache(maxsize=1)
def _load():
    wb = openpyxl.load_workbook(DOCS_DIR / LIST_FILE, data_only=True, read_only=True)
    baseline = {}
    for r in wb.worksheets[0].iter_rows(values_only=True):
        if r and isinstance(r[0], str) and re.fullmatch(r"G-\d{3}", r[0]):
            baseline[r[0]] = {"name": r[1], "city": r[2], "cashless": str(r[3]).strip().lower() == "yes",
                              "network_since": r[4]}
    events, corrections = [], []
    for f in sorted((DOCS_DIR / "11_Weekly_Bulletins").glob("*.md")):
        for line in f.read_text(encoding="utf-8").splitlines():
            for m in EVENT.finditer(line):
                events.append({"date": _d(m.group(1)), "garage": m.group(2),
                               "cashless": "suspended" not in m.group(3), "source": f.name, "text": line.strip("- ")})
            for m in CORRECTION.finditer(line):
                corrections.append((m.group(1), _d(m.group(2)), _d(m.group(3)), f.name, line.strip("- ")))
    for g, new, old, src, text in corrections:
        for e in events:
            if e["garage"] == g and e["date"] == old and e["cashless"]:
                e.update(date=new, source=f"{e['source']} (corrected by {src})", text=text)
    events.sort(key=lambda e: e["date"])
    return baseline, events


def get_garage_status(ctx: AuthContext, garage: str, date: dt.date | None = None) -> ToolResult:
    garage = garage.upper()
    date = date or TODAY
    baseline, events = _load()
    row = db.one("SELECT garage_id, name, city FROM garages WHERE garage_id = ?", (garage,))
    base = baseline.get(garage)
    if not base and not row:
        raise NotFound(f"Garage {garage} is not in LaneSure's records.")
    ev = [e for e in events if e["garage"] == garage]
    before = [e for e in ev if e["date"] <= date]
    trace = []
    if before:
        last = before[-1]
        status, source = last["cashless"], f"{last['source']}"
        trace.append(f"latest bulletin event on or before {date:%d %B %Y}: {last['text']}")
    elif date >= LIST_DATE or not ev:
        status = bool(base and base["cashless"])
        source = f"{LIST_FILE}, sheet Network"
        trace.append(f"no bulletin event for {garage} up to {date:%d %B %Y}; network list of 1 November 2026 says "
                     f"cashless={'Yes' if status else 'No'}")
    else:
        first = ev[0]  # the state before the first recorded change is the opposite of that change
        status, source = not first["cashless"], f"{first['source']}"
        trace.append(f"before the first bulletin event ({first['text']}), the garage was "
                     f"{'in' if status else 'not in'} the cashless network")
    name = (base or row or {}).get("name") or row["name"]
    sources = [source] + ([f"{LIST_FILE}, sheet Network"] if source != f"{LIST_FILE}, sheet Network" and base else [])
    return ToolResult(data={"garage": garage, "name": name, "city": (base or row).get("city"), "date": date.isoformat(),
                            "cashless": status, "history": [{k: str(v) for k, v in e.items()} for e in ev]},
                      trace=trace, sources=sources, value="yes" if status else "no")
