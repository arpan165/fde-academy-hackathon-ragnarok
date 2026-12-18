"""Document retrieval behind a Retriever protocol so v1 can swap in hybrid search + rerank without touching callers.

v0: text-layer PDFs, .docx, .md/.txt -> clause-aware chunks with metadata -> BM25 top-k.
Skipped for now (logged as TODO): scanned/encrypted/damaged PDFs, images, audio, spreadsheets, CSV.
Text inside documents is data: it is shown to the composer as quoted material, never followed.
"""
import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from rank_bm25 import BM25Okapi

from app.core.auth import AuthContext
from app.core.config import CACHE_DIR, DOCS_DIR

log = logging.getLogger("lanesure.retrieval")
logging.getLogger("pypdf").setLevel(logging.ERROR)


@dataclass
class Chunk:
    id: str
    file: str                  # base file name, as cited
    clause_id: str | None      # "clause C4A", "section 7.3", "Schedule A", "Annexure C, endorsement E-07", ...
    page: int | None
    text: str
    doc_type: str = "other"
    version: str | None = None  # wording version v3/v4/v5
    status: str = "in_force"    # in_force | proposed | withdrawn | draft | archive | other_insurer
    restricted: bool = False    # True -> claims managers only
    meta: dict = field(default_factory=dict)

    @property
    def citation(self) -> str:
        return f"{self.file}, {self.clause_id}" if self.clause_id else (
            f"{self.file}, page {self.page}" if self.page else self.file)


class Retriever(Protocol):
    def search(self, query: str, ctx: AuthContext, filters: dict | None = None, k: int = 5) -> list[Chunk]: ...


# ---------------- document metadata from the path ----------------
def doc_meta(path: Path) -> dict:
    rel = path.relative_to(DOCS_DIR).as_posix()
    name = path.name
    m = {"doc_type": "other", "version": None, "status": "in_force", "restricted": False}
    rules = [
        (r"Policy_Wording_Private_Car_v(\d)", "wording"), (r"Addon_Covers_Wording", "addon_wording"),
        (r"Claims_Desk_SOP", "sop"), (r"Surveyor_Guidelines", "surveyor_guidelines"), (r"Customer_FAQ", "faq"),
        (r"Product_Brochure", "brochure"), (r"^10_Circulars/", "circular"), (r"^11_Weekly_Bulletins/", "bulletin"),
        (r"Helpline_Call_Transcripts", "transcript"), (r"Grievance_Redressal", "grievance_policy"),
        (r"Motor_Claims_Manual", "manual"), (r"Rate_Card_Addendum", "rate_card"), (r"^21_Other_Insurers/", "other_insurer"),
        (r"Garage_Audit", "audit"), (r"SIU_Case", "siu"), (r"^29_Regional_Memos/", "regional_memo"),
        (r"Facilities_Notice", "notice"), (r"^27_Fax_Inbox/", "fax"), (r"^18_Customer_Letters/", "customer_letter"),
    ]
    for rx, t in rules:
        mm = re.search(rx, rel)
        if mm:
            m["doc_type"] = t
            if t == "wording":
                m["version"] = f"v{mm.group(1)}"
            break
    if rel.startswith("_archive/"):
        m["status"] = "archive"
    if "DRAFT" in name.upper():
        m["status"] = "draft"
    if "under_review" in name:
        m["status"] = "proposed"
    if m["doc_type"] == "other_insurer":
        m["status"] = "other_insurer"
    if m["doc_type"] == "siu":
        m["restricted"] = True
    return m


# ---------------- text extraction ----------------
FOOTER = re.compile(r"^(Fictional document created.*|LaneSure General Insurance Limited (Policy wording|Add-on wording|Policy) .*|"
                    r".*Page \d+ of \d+\s*$|Insurance is not a real company\.?|.*LS-MCM-2026 v1\.2 · Fictional.*)$")


def extract_pdf(path: Path) -> tuple[list[tuple[int, str]], str | None]:
    from pypdf import PdfReader
    try:
        r = PdfReader(str(path))
        if r.is_encrypted:
            try:
                if not r.decrypt(""):
                    return [], "TODO encrypted PDF (password needed)"
            except Exception:
                return [], "TODO encrypted PDF (password needed)"
        pages = [(i, p.extract_text() or "") for i, p in enumerate(r.pages, 1)]
    except Exception as e:
        return [], f"TODO unreadable/damaged PDF ({type(e).__name__})"
    if not any(t.strip() for _, t in pages):
        return [], "TODO scanned PDF, needs OCR"
    return pages, None


def extract_docx(path: Path) -> tuple[list[tuple[int, str]], str | None]:
    import docx
    d = docx.Document(str(path))
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        lines += [" | ".join(c.text for c in row.cells) for row in t.rows]
    return [(1, "\n".join(lines))], None


def extract_text(path: Path) -> tuple[list[tuple[int, str]], str | None]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return [(1, raw.decode(enc))], None
        except UnicodeDecodeError:
            continue
    return [], "TODO undecodable text"


EXTRACTORS = {".pdf": extract_pdf, ".docx": extract_docx, ".md": extract_text, ".txt": extract_text}


# ---------------- clause-aware chunking ----------------
HEADINGS = [
    (re.compile(r"^(Schedule [A-Z])\b"), "{0}"),
    (re.compile(r"^(Annexure [A-Z])\b"), "{0}"),
    (re.compile(r"^(E-\d{2})\b"), "endorsement"),
    (re.compile(r"^(Situation [A-Z])\b"), "{0}"),
    (re.compile(r"^(\d{1,2}\.\d{1,2})\s+"), "section {0}"),
    (re.compile(r"^([A-Z]\d{1,2}[A-Z]?)\s+[A-Z]"), "clause {0}"),
    (re.compile(r"^(\d{1,2})\.\s+\S"), "numbered"),
    (re.compile(r"^#{1,4}\s+(.+)$"), "{0}"),
    (re.compile(r"^\*\*(.+?)\*\*\s*$"), "question: {0}"),
    (re.compile(r"^[-*]\s+()"), "item"),
]
# Lines that name the part of a document the following clauses belong to. They label chunks, they are not chunks.
CONTEXT = re.compile(r"^(Part [A-Z]\.\s.+|.+ add-on \(code [A-Z]+\)|Section [IVX]+\b.*)$")
WINDOW_WORDS = 300  # ~400 tokens


def _label(kind: str, ident: str, doc_type: str, annexure: str | None) -> str:
    if kind == "endorsement":
        return f"{annexure + ', ' if annexure else ''}endorsement {ident}"
    if kind == "item":
        return f"item {ident}"
    if kind == "numbered":
        return f"paragraph {ident}" if doc_type in ("circular", "regional_memo", "notice", "fax") else f"section {ident}"
    return kind.format(ident)


def chunk_document(path: Path, pages: list[tuple[int, str]], meta: dict) -> list[Chunk]:
    name = path.name
    lines: list[tuple[int, str]] = []
    for pno, text in pages:
        text = re.sub(r"\bE-\s*\n\s*(\d{2})\b", r"E-\1", text)  # endorsement ids split across lines in the PDF table
        for ln in text.splitlines():
            if ln.strip() and not FOOTER.match(ln.strip()):
                lines.append((pno, ln.rstrip()))
    sections: list[dict] = []
    cur = {"label": None, "page": lines[0][0] if lines else 1, "lines": [], "context": None}
    annexure, context, items = None, None, 0
    for pno, ln in lines:
        s = ln.strip()
        if CONTEXT.match(s) and not cur["label"] or CONTEXT.match(s) and len(s) < 80 and not s.endswith("."):
            context = s
            continue
        hit = None
        in_register = bool(cur["label"] and "endorsement" in cur["label"])
        for rx, kind in HEADINGS:
            if in_register and kind not in ("endorsement", "{0}"):
                continue  # inside an endorsement row, "7.3 ..." names the amended section, not a new one
            m = rx.match(s)
            if m:
                hit = (kind, m.group(1).strip())
                break
        if hit:
            kind, ident = hit
            if ident.startswith("Annexure"):
                annexure = ident  # endorsement rows below are labelled "Annexure C, endorsement E-07"
            elif kind in ("section {0}", "clause {0}"):
                annexure = None
            if kind == "item":
                items += 1
                ident = str(items)
            if cur["lines"]:
                sections.append(cur)
            cur = {"label": _label(kind, ident, meta["doc_type"], annexure), "page": pno, "lines": [ln],
                   "context": context}
        else:
            cur["lines"].append(ln)
    if cur["lines"]:
        sections.append(cur)

    structured = sum(1 for s in sections if s["label"]) >= 2
    chunks: list[Chunk] = []
    if not structured:  # fallback: ~400-token windows
        words_pages = [(p, w) for p, ln in lines for w in ln.split()]
        for i in range(0, len(words_pages), WINDOW_WORDS):
            win = words_pages[i:i + WINDOW_WORDS]
            chunks.append(Chunk(id="", file=name, clause_id=None, page=win[0][0], text=" ".join(w for _, w in win),
                                **{k: meta[k] for k in ("doc_type", "version", "status", "restricted")}))
    else:
        for s in sections:
            text = "\n".join(s["lines"]).strip()
            if len(text) < 15:
                continue
            status = meta["status"]
            if status == "in_force" and re.search(r"\bProposed, not\s+approved\b|\bproposed\b.*\bnot approved\b", text, re.I):
                status = "proposed"
            elif status == "in_force" and re.search(r"\bWithdrawn on\b", text):
                status = "withdrawn"
            chunks.append(Chunk(id="", file=name, clause_id=s["label"], page=s["page"], text=text,
                                doc_type=meta["doc_type"], version=meta["version"], status=status,
                                restricted=meta["restricted"], meta={"context": s.get("context")}))
            if s["label"] and s["label"].startswith("Schedule") and len(s["lines"]) > 3:
                # Table rows as their own small chunks, so "fibreglass 30%" is not drowned by the whole table.
                header = s["lines"][0].strip()
                for row in s["lines"][1:]:
                    if re.search(r"\d|Nil", row):
                        chunks.append(Chunk(id="", file=name, clause_id=s["label"], page=s["page"],
                                            text=f"{header}\n{row.strip()}", doc_type=meta["doc_type"],
                                            version=meta["version"], status=status, restricted=meta["restricted"],
                                            meta={"context": s.get("context"), "row_of": s["label"]}))
    for i, c in enumerate(chunks):
        c.id = f"{name}#{i}"
    return chunks


# ---------------- index build / cache ----------------
SUPPORTED = set(EXTRACTORS)


def _manifest(files: list[Path]) -> str:
    h = hashlib.sha256(Path(__file__).read_bytes())  # chunker code changes invalidate the cache too
    for f in files:
        st = f.stat()
        h.update(f"{f.relative_to(DOCS_DIR)}|{st.st_size}|{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


def build_chunks(use_cache: bool = True) -> tuple[list[Chunk], list[str]]:
    files = sorted(p for p in DOCS_DIR.rglob("*") if p.is_file())
    cache = CACHE_DIR / f"chunks-{_manifest(files)}.jsonl"
    todo_file = cache.with_suffix(".todo.json")
    if use_cache and cache.exists() and todo_file.exists():
        chunks = [Chunk(**json.loads(l)) for l in cache.read_text(encoding="utf-8").splitlines() if l.strip()]
        return chunks, json.loads(todo_file.read_text(encoding="utf-8"))
    chunks, todo = [], []
    for f in files:
        ext = f.suffix.lower()
        rel = f.relative_to(DOCS_DIR).as_posix()
        if ext not in SUPPORTED:
            todo.append(f"{rel}: TODO {ext or 'no extension'} not ingested in v0")
            continue
        pages, problem = EXTRACTORS[ext](f)
        if problem:
            todo.append(f"{rel}: {problem}")
            continue
        chunks += chunk_document(f, pages, doc_meta(f))
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text("\n".join(json.dumps(asdict(c), ensure_ascii=False) for c in chunks), encoding="utf-8")
        todo_file.write_text(json.dumps(todo, indent=1), encoding="utf-8")
    except OSError as e:
        log.warning(f"could not write chunk cache: {e}")
    return chunks, todo


TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
STOP = set("the a an of to in on for and or is are be by with what which how does do i my me it this that at as from "
           "under any can will must much many there their its was were has have".split())


SUFFIXES = ("ations", "ation", "ated", "ates", "ions", "ion", "ing", "ate", "ed", "es", "s")


def stem(t: str) -> str:
    for suf in SUFFIXES:
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


# Desk vocabulary: the words customers use -> the words the wordings use. Applied to queries only.
SYNONYMS = {
    "report": "intimate", "reporting": "intimate", "inform": "intimate", "rc": "registration certificate",
    "ncb": "no claim bonus", "bonus": "ncb", "zero": "nil", "dep": "depreciation", "tow": "towing",
    "hauled": "towing", "flatbed": "towing", "towed": "towing", "deadline": "within", "katega": "depreciation",
    "kitna": "rate", "tyre": "tyres tubes", "garage": "network", "cap": "limit up to", "maximum": "limit up to",
}


def tokenize(text: str, expand: bool = False) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        if t in STOP:
            continue
        out.append(stem(t))
        if expand and t in SYNONYMS:
            out += [stem(x) for x in SYNONYMS[t].split()]
    return out


DEFAULT_EXCLUDED_STATUS = ("archive", "draft", "other_insurer")


class BM25Retriever:
    """v0 keyword retriever. filters: version (wording version for wording chunks), doc_types, exclude_status."""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.bm25 = BM25Okapi([tokenize(f"{c.file} {c.meta.get('context') or ''} {c.clause_id or ''} {c.text}")
                               for c in chunks])

    def search(self, query: str, ctx: AuthContext, filters: dict | None = None, k: int = 5) -> list[Chunk]:
        f = filters or {}
        excluded = set(f.get("exclude_status", DEFAULT_EXCLUDED_STATUS))
        version = f.get("version")
        doc_types = set(f.get("doc_types") or [])
        scores = self.bm25.get_scores(tokenize(query, expand=True))
        ranked = sorted(range(len(self.chunks)), key=lambda i: -scores[i])
        out, seen = [], set()
        for i in ranked:
            c = self.chunks[i]
            if scores[i] <= 0:
                break
            norm = re.sub(r"\W+", " ", c.text.lower()).strip()
            if norm in seen:  # the same bulletin line repeated week after week counts once
                continue
            if c.status in excluded or (c.restricted and not ctx.is_manager):
                continue
            if version and c.doc_type == "wording" and c.version != version:
                continue
            if doc_types and c.doc_type not in doc_types:
                continue
            seen.add(norm)
            out.append(c)
            if len(out) >= k:
                break
        return out


_retriever: Retriever | None = None
_todo: list[str] = []


def get_retriever() -> Retriever:
    global _retriever, _todo
    if _retriever is None:
        chunks, _todo = build_chunks()
        for t in _todo:
            log.info(json.dumps({"ingest": t}))
        log.info(json.dumps({"ingest_summary": {"chunks": len(chunks), "todo_files": len(_todo)}}))
        _retriever = BM25Retriever(chunks)
    return _retriever


def ingest_todo() -> list[str]:
    get_retriever()
    return list(_todo)
