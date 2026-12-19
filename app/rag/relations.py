"""Supersession graph and temporal resolver.

Relations are parsed from the documents' own words (never inferred from similarity):
  withdraws        "Circular LS/CL/2026/33 ... is withdrawn with effect from 20 October 2026"
  replaces         "This replaces the limit in SOP section 4 for collision claims" (+ the circular's effective date)
  amends           Annexure C register rows: "E-07 | 7.3 | ... | 1 November 2026 | Approved"
  cross_references "paragraph 3 of circular LS/CL/2026/41", "Sections 4.6 and 4.7 of the Motor Claims Manual",
                   "SOP section 4", "clause C4A", "section 9.5"
  uses_definition  a manual/circular chunk that uses a term defined in manual section 1 ("Metro City" -> 1.14)
  expires          "This circular lapses on 30 September 2025"

resolve() takes the ranked hits plus the question's context (relevant date, city/region, cause) and returns the
evidence actually in force, with a trace of citations explaining each step.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .ingest import CIRCULAR_ID, LONG_DATE, dates_in
from .models import Chunk

MANUAL = "16_Motor_Claims_Manual_2026.pdf"
SOP = "04_Claims_Desk_SOP.docx"


def circular_key(file_or_id: str) -> str | None:
    m = CIRCULAR_ID.search(file_or_id.replace("_", "-"))
    return f"LS/CL/{m.group(1)}/{int(m.group(2))}" if m else None


@dataclass
class Relation:
    src: str            # chunk_id
    relation: str
    dst: str            # "<file>#<label>" or "<circular id>" or "<file>#*"
    date: str | None = None
    scope: str | None = None   # e.g. claim cause "collision"

    def to_dict(self):
        return self.__dict__


@dataclass
class Graph:
    relations: list[Relation] = field(default_factory=list)
    by_key: dict[str, list[Chunk]] = field(default_factory=dict)     # "<file>#<label>" -> chunks
    by_circular: dict[str, list[Chunk]] = field(default_factory=dict)
    by_id: dict[str, Chunk] = field(default_factory=dict)

    def targets(self, key: str) -> list[Chunk]:
        if key in self.by_circular:
            return self.by_circular[key]
        if "#" in key:
            f, label = key.split("#", 1)
            if label == "*":
                return [c for k, cs in self.by_key.items() if k.startswith(f + "#") for c in cs]
            return self.by_key.get(key, [])
        return []

    def incoming(self, chunk: Chunk) -> list[Relation]:
        keys = {self.key(chunk)}
        if ck := circular_key(chunk.metadata.source_file):
            keys.add(ck)
            if chunk.metadata.clause:
                keys.add(f"{ck}#{chunk.metadata.clause}")
        return [r for r in self.relations if r.dst in keys]

    @staticmethod
    def key(chunk: Chunk) -> str:
        return f"{chunk.metadata.source_file}#{chunk.metadata.clause}"

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([r.to_dict() for r in self.relations], indent=1, ensure_ascii=False), encoding="utf-8")


DEF_RE = re.compile(r"^(1\.\d{1,2})\s+([A-Z][A-Za-z\- ]{2,40}?):")


def build_graph(chunks: list[Chunk]) -> Graph:
    g = Graph()
    for c in chunks:
        g.by_id[c.chunk_id] = c
        g.by_key.setdefault(g.key(c), []).append(c)
        if ck := circular_key(c.metadata.source_file):
            g.by_circular.setdefault(ck, []).append(c)
            if c.metadata.clause:
                g.by_key.setdefault(f"{ck}#{c.metadata.clause}", []).append(c)
    # defined terms from manual section 1
    terms = {}
    for c in chunks:
        if c.metadata.source_file == MANUAL and (m := DEF_RE.match(c.text)):
            terms[m.group(2).strip()] = f"{MANUAL}#section {m.group(1)}"

    # Only distinctive defined terms become edges: generic ones ("Claims Manager", "Circular") appear everywhere.
    uses = {t: sum(1 for c in chunks if re.search(rf"\b{re.escape(t)}\b", c.text, re.I)) for t in terms}
    terms = {t: d for t, d in terms.items() if uses[t] <= 12}

    for c in chunks:
        m, text = c.metadata, re.sub(r"\s+", " ", c.text)
        if m.status == "unavailable":
            continue
        for rel, dst in m.relations:  # already parsed at ingest (endorsement amends)
            g.relations.append(Relation(c.chunk_id, rel, dst, m.effective_from))
        for w in re.finditer(r"Circular (LS/CL/\d{4}/\d+)[^.]*?is withdrawn with effect from (\d{1,2} [A-Z][a-z]+ 20\d{2})", text):
            g.relations.append(Relation(c.chunk_id, "withdraws", circular_key(w.group(1)), dates_in(w.group(2))[0]))
        for r in re.finditer(r"replaces the (?:limit|rule|rate)s? in (SOP section (\d+)|section (\d{1,2}\.\d{1,2}))(?: of the [A-Za-z ]+?)?(?: for (\w+) claims)?", text):
            dst = f"{SOP}#section {r.group(2)}" if r.group(2) else f"{MANUAL}#section {r.group(3)}"
            g.relations.append(Relation(c.chunk_id, "replaces", dst, m.effective_from, r.group(4)))
        if lp := re.search(r"lapses on (\d{1,2} [A-Z][a-z]+ 20\d{2})", text):
            g.relations.append(Relation(c.chunk_id, "expires", f"{m.source_file}#*", dates_in(lp.group(1))[0]))
        for x in re.finditer(r"paragraph (\d+) of circular (LS/CL/\d{4}/\d+)", text):
            g.relations.append(Relation(c.chunk_id, "cross_references", f"{circular_key(x.group(2))}#paragraph {x.group(1)}"))
        for x in re.finditer(r"Sections? (\d{1,2}\.\d{1,2})(?: and (\d{1,2}\.\d{1,2}))? of the Motor Claims Manual", text):
            for s in filter(None, x.groups()):
                g.relations.append(Relation(c.chunk_id, "cross_references", f"{MANUAL}#section {s}"))
        for x in re.finditer(r"\bSOP section (\d+)", text):
            g.relations.append(Relation(c.chunk_id, "cross_references", f"{SOP}#section {x.group(1)}"))
        if m.source_file == MANUAL:
            for x in re.finditer(r"(?<![\d.])(?:sections? |under |in |see |meets? |and )(\d{1,2}\.\d{1,2})\b", text, re.I):
                if f"section {x.group(1)}" != m.clause:
                    g.relations.append(Relation(c.chunk_id, "cross_references", f"{MANUAL}#section {x.group(1)}"))
        if m.document_role in ("manual", "circular", "sop", "regional_memo") and not re.match(r"section 1\.\d+$", m.clause or ""):
            for term, dst in terms.items():
                if re.search(rf"\b{re.escape(term)}\b", text, re.I):
                    g.relations.append(Relation(c.chunk_id, "uses_definition", dst))
    return g


# ---------------------------------------------------------------- resolver
@dataclass
class Context:
    as_of: dt.date
    loss_date: dt.date | None = None
    intimation_date: dt.date | None = None
    city: str | None = None
    region: str | None = None
    cause: str | None = None   # collision | flood
    named_docs: frozenset = frozenset()  # document ids the question names ("NR-2/2026/14"): always shown


def _d(s: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def in_force(c: Chunk, ctx: Context, g: Graph) -> tuple[bool, str]:
    """Is this rule in force on ctx.as_of for ctx's place and cause? Returns (ok, reason)."""
    m = c.metadata
    if m.status in ("proposed", "withdrawn", "draft", "superseded", "foreign", "archived", "stale"):
        return False, f"{c.citation} is {m.status}"
    if m.evidence_type in ("rule", "definition", "table_row"):
        f, t = _d(m.effective_from), _d(m.effective_to)
        on = {"loss_date": ctx.loss_date, "intimation_date": ctx.intimation_date}.get(m.window_basis or "") or ctx.as_of
        what = f"for {m.window_basis.replace('_', ' ')}s " if m.window_basis else ""
        if f and on < f and m.document_role not in ("policy_wording",):
            return False, f"{c.citation} applies {what}only from {f:%d %B %Y}"
        if t and on > t and m.document_role not in ("policy_wording",):
            return False, f"{c.citation} applies {what}only up to {t:%d %B %Y}"
    for r in g.incoming(c):
        rd = _d(r.date)
        if r.relation == "withdraws" and (rd is None or rd <= ctx.as_of):
            src = g.by_id[r.src]
            return False, f"{c.citation} was withdrawn by {src.citation} from {rd:%d %B %Y}" if rd else f"withdrawn by {src.citation}"
    for r in g.relations:
        if r.relation == "expires" and r.dst == f"{m.source_file}#*" and (rd := _d(r.date)) and ctx.as_of > rd:
            return False, f"{m.source_file} lapsed on {rd:%d %B %Y}"
    if m.document_role in ("circular", "regional_memo"):
        named = any(d in (m.context or "").upper().replace("-", "/") for d in ctx.named_docs)
        if m.region and ctx.region and m.region != ctx.region and not named:
            return False, f"{c.citation} applies only to {m.region}"
    return True, ""


def resolve(hits: list[Chunk], ctx: Context, g: Graph, max_added: int = 6) -> tuple[list[Chunk], list[str], list[Chunk]]:
    """Return (evidence in force, trace, unavailable chunks reached by following relations)."""
    evidence, trace, unavailable, seen = [], [], [], set()
    deferred: list[tuple[Chunk, str]] = []  # cross-references/definitions go after every primary hit

    def push(c: Chunk, why: str | None = None, after: Chunk | None = None):
        if c.chunk_id in seen or any(e.citation == c.citation for e in evidence):
            return
        seen.add(c.chunk_id)
        if c.metadata.status == "unavailable":
            unavailable.append(c)
            trace.append(f"needed {c.metadata.source_file} but it is unreadable")
            return
        if after is not None and after in evidence:
            evidence.insert(evidence.index(after) + 1, c)  # the rule in force sits next to the one it changes
        else:
            evidence.append(c)
        if why:
            trace.append(why)

    added = 0
    for h in hits:
        ok, why = in_force(h, ctx, g)
        if not ok:
            trace.append(f"excluded: {why}")
            # a withdrawn/expired hit still leads to what replaced it
        else:
            push(h)
        for r in g.incoming(h):
            src = g.by_id.get(r.src)
            if not src or added >= max_added:
                continue
            rd = _d(r.date)
            if r.relation == "amends":
                sok, swhy = in_force(src, ctx, g)
                if sok and (rd is None or rd <= ctx.as_of):
                    push(src, f"IN FORCE: {src.citation} (from {rd:%d %B %Y}) amends {h.citation}" if rd else None, after=h); added += 1
                else:
                    trace.append(f"not applied: {swhy or src.citation + ' not yet in force'}")
            elif r.relation == "replaces":
                if r.scope and ctx.cause and r.scope != ctx.cause:
                    trace.append(f"{src.citation} replaces {h.citation} only for {r.scope} claims; not applied to {ctx.cause}")
                    continue
                if rd and rd > ctx.as_of:
                    trace.append(f"{src.citation} replaces {h.citation} only from {rd:%d %B %Y}")
                    continue
                push(src, f"IN FORCE: {src.citation}" + (f" (from {rd:%d %B %Y})" if rd else "") + f" replaces {h.citation}"
                          + (f" for {r.scope} claims" if r.scope else ""), after=h); added += 1
            elif r.relation == "withdraws" and (rd is None or rd <= ctx.as_of):
                push(src, f"{h.citation} withdrawn by {src.citation}"); added += 1
        for rel, dst in [(r.relation, r.dst) for r in g.relations if r.src == h.chunk_id]:
            if added >= max_added:
                break
            if rel in ("cross_references", "uses_definition", "replaces", "withdraws"):
                for t in g.targets(dst)[:2]:
                    if rel == "withdraws":
                        trace.append(f"{h.citation} withdraws {t.citation}")
                        seen.add(t.chunk_id)
                        continue
                    tok, twhy = in_force(t, ctx, g) if t.metadata.status != "unavailable" else (True, "")
                    if tok:
                        deferred.append((t, f"{h.citation} refers to {t.citation}")); added += 1
                    else:
                        trace.append(f"not applied: {twhy}")
    # a hit on a definition (manual 1.x) brings the rules that rely on it, e.g. 1.16 night-time loss -> 4.7
    for h in hits[:6]:
        if h.metadata.evidence_type == "definition":
            users = [g.by_id[r.src] for r in g.relations
                     if r.relation in ("cross_references", "uses_definition") and r.dst == f"{h.metadata.source_file}#{h.metadata.clause}"
                     and r.src in g.by_id]
            for u in [u for u in users if u.metadata.evidence_type == "rule" and in_force(u, ctx, g)[0]][:2]:
                deferred.insert(0, (u, f"{h.citation} is applied by {u.citation}"))
    for t, why in deferred:
        push(t, why)
    # drop anything that a later step showed to be withdrawn
    evidence = [c for c in evidence if in_force(c, ctx, g)[0]]
    return evidence, trace, unavailable
