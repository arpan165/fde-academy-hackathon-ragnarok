"""Hybrid retrieval: hard metadata filters -> BM25 + Qdrant dense (fastembed) -> RRF -> boosts -> optional
cross-encoder rerank -> supersession resolver -> EvidenceSet.

Qdrant runs embedded (qdrant-client local mode, files under index/qdrant): no server to operate. If qdrant-client,
fastembed or the model is unavailable, retrieval silently falls back to BM25 only.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable

from rank_bm25 import BM25Okapi

from .ingest import ROOT, IngestionConfig, ingest_data_room, ingest_file
from .models import NOT_CURRENT, Chunk, EvidenceSet, RetrievalQuery, RetrievalResult
from .relations import Context, Graph, build_graph, in_force, resolve

log = logging.getLogger("lanesure.rag")
INDEX_DIR = Path(os.environ.get("RAG_INDEX_DIR", ROOT / "index"))
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
RERANK_MODEL = os.environ.get("RAG_RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2")
MODEL_CACHE = os.environ.get("FASTEMBED_CACHE_PATH", str(ROOT / "index" / "models"))
RRF_K = 60
COLLECTION = "lanesure_chunks"

# ---------------------------------------------------------------- lexical
TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
STOP = set("the a an of to in on for and or is are be by with what which how does do i my me it this that at as from "
           "under any can will must much many there their its was were has have".split())
SUFFIXES = ("ations", "ation", "ated", "ates", "ions", "ion", "ing", "ate", "ed", "es", "s")
# Insurance vocabulary: customer words -> wording words. Applied to queries only.
SYNONYMS = {
    "report": "intimate", "reporting": "intimate", "inform": "intimate", "rc": "registration certificate",
    "ncb": "no claim bonus", "bonus": "ncb", "zero": "nil", "dep": "depreciation", "zd": "nil depreciation",
    "od": "own damage", "idv": "insured declared value", "tow": "towing", "hauled": "towing", "flatbed": "towing",
    "towed": "towing", "deadline": "within", "katega": "depreciation", "kitna": "rate", "tyre": "tyres tubes",
    "cap": "limit up to", "maximum": "limit up to", "most": "limit up to", "consumable": "consumables",
    "deductible": "compulsory deductible", "photos": "photographs", "photo": "photographs",
    "hospitalisation": "hospital", "garage": "network", "authorised": "authorisation", "authorized": "authorisation",
    "payable": "calculated order", "owe": "payable calculated order", "calculate": "calculated order", "pay": "payable",
    "began": "commence", "begins": "commence", "started": "commence",
}


def stem(t: str) -> str:
    for suf in SUFFIXES:
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


def expand_query(text: str) -> str:
    """Spell out desk shorthand for the dense model and the reranker ("RC book" -> registration certificate)."""
    extra = [SYNONYMS[t] for t in dict.fromkeys(TOKEN.findall(text.lower())) if t in SYNONYMS]
    return text + (" (" + "; ".join(extra) + ")" if extra else "")


def tokenize(text: str, expand: bool = False) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        if t in STOP:
            continue
        out.append(stem(t))
        if expand and t in SYNONYMS:
            out += [stem(x) for x in SYNONYMS[t].split()]
    return out


def index_text(c: Chunk) -> str:
    m = c.metadata
    return " ".join(filter(None, [m.source_file.replace("_", " "), m.context, m.clause, m.sheet, c.text]))


BOILERPLATE = re.compile(r"(?im)^(LaneSure General .?nsurance Limited.*|Claims Department.*|Corporate Office.*|Head of Claims\s*$|"
                         r"To:.*|Date:.*|Regional Claims (Office|Head).*|Fictional document.*|Insurance is not a real company.*)$")


def dense_text(c: Chunk) -> str:
    """What gets embedded: meaning only. Letterheads and file names make every chunk look alike to a small model."""
    m = c.metadata
    body = BOILERPLATE.sub("", c.text)
    return " ".join(filter(None, [m.context, m.clause, m.sheet, re.sub(r"\s+", " ", body).strip()]))[:2000]


# ---------------------------------------------------------------- dense (Qdrant embedded + fastembed)
class DenseIndex:
    def __init__(self, path: Path):
        self.path = path
        self.client = None
        self.model = None
        self.ok = False

    def _embedder(self):
        if self.model is None:
            from fastembed import TextEmbedding
            self.model = TextEmbedding(EMBED_MODEL, cache_dir=MODEL_CACHE)
        return self.model

    def build(self, chunks: list[Chunk]) -> bool:
        try:
            from qdrant_client import QdrantClient, models as qm
            emb = self._embedder()
            vecs = list(emb.embed([dense_text(c) for c in chunks], batch_size=64))
            self.path.mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(self.path))
            if self.client.collection_exists(COLLECTION):
                self.client.delete_collection(COLLECTION)
            self.client.create_collection(COLLECTION, vectors_config=qm.VectorParams(size=len(vecs[0]), distance=qm.Distance.COSINE))
            self.client.upsert(COLLECTION, points=[
                qm.PointStruct(id=i, vector=v.tolist(), payload=_payload(c)) for i, (c, v) in enumerate(zip(chunks, vecs))])
            self.ok = True
        except Exception as e:  # missing library/model: BM25 only
            log.warning(json.dumps({"dense_index": f"disabled: {type(e).__name__}: {str(e)[:120]}"}))
            self.ok = False
        return self.ok

    def load(self) -> bool:
        try:
            from qdrant_client import QdrantClient
            self.client = QdrantClient(path=str(self.path))
            import atexit
            atexit.register(self.client.close)
            self.ok = self.client.collection_exists(COLLECTION)
            if self.ok:
                self._embedder()
        except Exception as e:
            log.warning(json.dumps({"dense_index": f"not loaded: {type(e).__name__}: {str(e)[:120]}"}))
            self.ok = False
        return self.ok

    def search(self, text: str, allowed_ids: set[int] | None, limit: int = 30) -> list[tuple[int, float]]:
        if not self.ok:
            return []
        from qdrant_client import models as qm
        vec = next(iter(self._embedder().query_embed([text]))).tolist()
        flt = None
        if allowed_ids is not None:  # hard filters already applied in Python; Qdrant searches only that set
            flt = qm.Filter(must=[qm.HasIdCondition(has_id=list(allowed_ids))])
        res = self.client.query_points(COLLECTION, query=vec, query_filter=flt, limit=limit, with_payload=False)
        return [(p.id, p.score) for p in res.points]


def _payload(c: Chunk) -> dict:
    m = c.metadata
    return {"chunk_id": c.chunk_id, "source_file": m.source_file, "document_role": m.document_role, "status": m.status,
            "policy_version": m.policy_version, "access_class": m.access_class, "insurer": m.insurer,
            "effective_from": m.effective_from, "effective_to": m.effective_to, "region": m.region,
            "claim_cause": m.claim_cause, "claim_no": m.claim_no, "citation": c.citation}


class Reranker:
    def __init__(self):
        self.model = None
        self.failed = False

    def scores(self, query: str, chunks: list[Chunk], budget_s: float = 1.5) -> list[float] | None:
        if self.failed or os.environ.get("RAG_RERANK", "1") == "0":
            return None
        try:
            if self.model is None:
                from fastembed.rerank.cross_encoder import TextCrossEncoder
                self.model = TextCrossEncoder(RERANK_MODEL, cache_dir=MODEL_CACHE)
            t0 = time.time()
            out = list(self.model.rerank(query, [dense_text(c)[:1200] for c in chunks]))
            if time.time() - t0 > budget_s:
                log.info(json.dumps({"rerank": f"over budget {time.time() - t0:.2f}s"}))
            return [float(x) for x in out]
        except Exception as e:
            log.warning(json.dumps({"rerank": f"disabled: {type(e).__name__}"}))
            self.failed = True
            return None


# ---------------------------------------------------------------- filters
RECORD_ROLES = {"approval_email", "field_note", "customer_letter", "call_recording", "fax", "customer_chat",
                "garage_audit", "siu_report", "it_ticket", "transcript"}
RECORD_WORDS = {"approval_email": r"\bemail|approval (mail|e-?mail)|approved by|rejected by",
                "transcript": r"\bhelpline|\bcall(er|s)?\b|transcript", "call_recording": r"record(ed|ing)|\bcall\b|helpline",
                "fax": r"\bfax", "customer_chat": r"\bchat|whatsapp|message", "customer_letter": r"letter|authoris|authoriz",
                "field_note": r"field note|surveyor|odometer", "garage_audit": r"\baudit", "siu_report": r"\bsiu\b|investigation"}
CONTACT = re.compile(r"(?:\+91[ -]?\d{5}[ -]?\d{5}|\b0\d{4}[ -]\d{5}\b|\b[6-9]\d{9}\b|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b)")


def mask_for_role(c: Chunk, role: str) -> Chunk:
    """Defence in depth: contacts in returned evidence are masked to the last four characters except for managers."""
    if role == "claims_manager" or not CONTACT.search(c.text):
        return c
    return replace(c, text=CONTACT.sub(lambda m: "XXXX" + m.group(0)[-4:], c.text))


def allowed(c: Chunk, q: RetrievalQuery) -> tuple[bool, str]:
    m = c.metadata
    if m.access_class == "siu_restricted" and q.user_role != "claims_manager" and not q.include_restricted:
        return False, "siu_restricted"
    if q.user_role == "customer" and m.document_role in ("approval_email", "transcript", "it_ticket", "siu_report",
                                                          "garage_audit"):
        return False, "internal record"
    if q.user_role == "customer" and m.document_role in RECORD_ROLES:
        if not m.claim_no or m.claim_no not in q.own_claim_ids:
            return False, "record of another customer"
    if m.document_role == "it_ticket":
        return False, "internal IT records are not claims evidence"
    if m.document_role in RECORD_ROLES and m.status != "unavailable":
        # A record about one claim is evidence only when the question names that claim or that kind of record.
        named_claims = set(re.findall(r"\bCL-\d{2}-\d{7}\b", q.text.upper()))
        kind = RECORD_WORDS.get(m.document_role)
        if m.claim_no and m.claim_no not in named_claims and not (kind and re.search(kind, q.text, re.I) and not named_claims):
            return False, "record about another claim"
        if not m.claim_no and not (kind and re.search(kind, q.text, re.I)):
            return False, "record not asked about"
    if m.status in NOT_CURRENT and m.status not in q.include_statuses and not q.include_drafts:
        return False, f"status {m.status}"
    if m.insurer not in q.insurers and "foreign" not in q.include_statuses:
        return False, "other insurer"
    if q.document_roles and m.document_role not in q.document_roles:
        return False, "role"
    if q.policy_version and m.document_role == "policy_wording" and m.policy_version and m.policy_version != q.policy_version:
        return False, "policy version"
    if q.region and m.region and m.document_role in ("circular", "regional_memo") and m.region != q.region \
            and not _names_document(q.text, m.context):
        return False, "region"  # a document the question names explicitly is always shown, so it can be explained
    if m.evidence_type in ("rule", "table_row", "definition") and m.document_role != "policy_wording":
        on = {"loss_date": q.loss_date, "intimation_date": q.intimation_date}.get(m.window_basis or "") or q.as_of
        f = _d(m.effective_from)
        if f and f > on and "future" not in q.include_statuses:
            return False, "not yet effective" if not m.window_basis else f"outside its {m.window_basis.replace('_', ' ')} window"
        t = _d(m.effective_to)
        if t and t < on:
            return False, "expired" if not m.window_basis else f"outside its {m.window_basis.replace('_', ' ')} window"
    if m.evidence_type == "event" and (f := _d(m.effective_from)) and f > q.as_of:
        return False, "event after the relevant date"
    return True, ""


DOC_ID = re.compile(r"\b(?:LS[/-]CL[/-]\d{4}[/-]\d{1,2}|[A-Z]{2}-\d/\d{4}/\d{1,2})\b", re.I)


def _names_document(text: str, context: str | None) -> bool:
    ids = {d.upper().replace("-", "/") for d in DOC_ID.findall(text or "")}
    ctx = (context or "").upper().replace("-", "/")
    return bool(ids) and any(d in ctx for d in ids)


def _d(s):
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


# ---------------------------------------------------------------- retriever
class HybridRetriever:
    """Metadata-first hybrid retriever. search() keeps the original API; retrieve() is the app entry point."""

    def __init__(self, chunks: Iterable[Chunk], embedder: Callable | None = None, reranker: Callable | None = None,
                 dense: DenseIndex | None = None, graph: Graph | None = None):
        self.chunks = list(chunks)
        self.bm25 = BM25Okapi([tokenize(index_text(c)) for c in self.chunks]) if self.chunks else None
        self.dense = dense
        self.graph = graph or build_graph(self.chunks)
        self.reranker = reranker
        self._ce = Reranker() if reranker is None and os.environ.get("RAG_RERANK", "1") != "0" else None
        self.pos = {c.chunk_id: i for i, c in enumerate(self.chunks)}

    def add_chunks(self, extra: list[Chunk]):
        """Runtime-only chunks (e.g. the decrypted SIU file): lexical search only, never persisted."""
        self.chunks += extra
        self.bm25 = BM25Okapi([tokenize(index_text(c)) for c in self.chunks])
        self.graph = build_graph(self.chunks)
        self.pos = {c.chunk_id: i for i, c in enumerate(self.chunks)}

    def search(self, query: RetrievalQuery, top_k: int = 8, rerank: bool = True) -> list[RetrievalResult]:
        if not self.chunks:
            return []
        ok_idx = [i for i, c in enumerate(self.chunks) if allowed(c, query)[0]]
        if not ok_idx:
            return []
        lex = self.bm25.get_scores(tokenize(query.text, expand=True))
        lex_rank = sorted((i for i in ok_idx if lex[i] > 0), key=lambda i: -lex[i])[:50]
        dense_hits = self.dense.search(expand_query(query.text), set(ok_idx), limit=50) if self.dense and self.dense.ok else []
        dense_rank = [i for i, _ in dense_hits if i < len(self.chunks)]
        dense_score = dict(dense_hits)
        fused: dict[int, float] = {}
        named = {d.upper().replace("-", "/") for d in re.findall(r"\b(?:LS[/-]CL[/-]\d{4}[/-]\d{1,2}|NR-\d/\d{4}/\d{1,2}|[A-Z]{2}-\d/\d{4}/\d{1,2})\b", query.text, re.I)}
        if named:
            for i in ok_idx:
                ctx_id = (self.chunks[i].metadata.context or "").upper().replace("-", "/")
                if any(d in ctx_id for d in named):
                    fused[i] = fused.get(i, 0.0)
        for rank_list in (lex_rank, dense_rank):
            for r, i in enumerate(rank_list):
                fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r + 1)
        ids = {x.upper() for x in re.findall(r"\b(?:CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6}|G-\d{3})\b", query.text, re.I)}
        clause_ids = set(re.findall(r"\b(?:clause\s+)?([A-H]\d{1,2}[A-Z]?)\b", query.text)) | set(
            re.findall(r"\b(\d{1,2}\.\d{1,2})\b", query.text))
        # a question that names a document ("memo NR-2/2026/14", "circular LS/CL/2026/43") wants that document
        doc_ids = {d.upper().replace("-", "/") for d in re.findall(r"\b(?:LS[/-]CL[/-]\d{4}[/-]\d{1,2}|NR-\d/\d{4}/\d{1,2}|[A-Z]{2}-\d/\d{4}/\d{1,2})\b", query.text, re.I)}
        for i in list(fused):
            m = self.chunks[i].metadata
            b = 0.0
            if doc_ids and m.context and any(d in m.context.upper().replace("-", "/") for d in doc_ids):
                b += 0.03
            if ids & {x for x in (m.claim_no, m.policy_no, m.garage_id) if x}:
                b += 0.02
            if m.clause and any(m.clause.endswith(" " + c) for c in clause_ids):
                b += 0.02
            if query.policy_version and m.policy_version == query.policy_version:
                b += 0.004
            b += {1: 0.006, 2: 0.005, 3: 0.003, 4: 0.001}.get(m.authority_tier, 0.0)
            if m.extraction_confidence in ("low", "none"):
                b -= 0.006
            if m.status in NOT_CURRENT:
                b -= 0.01
            if m.status == "unavailable" and (kind := RECORD_WORDS.get(m.document_role)) and re.search(kind, query.text, re.I):
                b += 0.03  # "the fax of 11 December": the unreadable record itself is the evidence
            if query.claim_cause and m.claim_cause and m.claim_cause != query.claim_cause:
                b -= 0.004
            fused[i] += b
        ranked = sorted(fused, key=lambda i: -fused[i])
        # one chunk per citation (scans OCR'd twice, repeated bulletin reminders)
        out, seen_cit, seen_txt = [], set(), set()
        for i in ranked:
            c = self.chunks[i]
            norm = re.sub(r"\W+", " ", c.text.lower()).strip()[:300]
            if c.citation in seen_cit or norm in seen_txt:
                continue
            seen_cit.add(c.citation); seen_txt.add(norm)
            out.append(i)
            if len(out) >= max(top_k, 20):
                break
        scores, ce_by_idx = None, {}
        if rerank and len(out) > 1:
            pool = out[:20]
            if self.reranker:
                scores = self.reranker(expand_query(query.text), [self.chunks[i] for i in pool])
            elif self._ce:
                scores = self._ce.scores(expand_query(query.text), [self.chunks[i] for i in pool])
            if scores:
                ce_by_idx = {pool[j]: scores[j] for j in range(len(pool))}
                # Blend: cross-encoder order, with RRF as a tie-breaker so boosts still count. An 'unavailable'
                # placeholder says "not readable", which a cross-encoder scores as irrelevant: it keeps its place.
                fixed = {j: pool[j] for j in range(len(pool)) if self.chunks[pool[j]].metadata.status == "unavailable"}
                movable = [j for j in range(len(pool)) if j not in fixed]
                order = sorted(movable, key=lambda j: -(scores[j] + 400 * fused[pool[j]]))
                reranked = [pool[j] for j in order]
                for j, idx in sorted(fixed.items()):
                    reranked.insert(j, idx)
                out = reranked + out[20:]
        results = []
        for rank, i in enumerate(out[:top_k]):
            results.append(RetrievalResult(chunk=self.chunks[i], score=fused[i], lexical_score=float(lex[i]),
                                           semantic_score=float(dense_score.get(i, 0.0)),
                                           rerank_score=float(ce_by_idx.get(i, 0.0)),
                                           reason="bm25" + ("+dense" if dense_rank else "") + ("+rerank" if scores else "")))
        return results

    def retrieve(self, question: str, query: RetrievalQuery, k: int = 6) -> EvidenceSet:
        hits = self.search(query, top_k=max(k, 8))
        ctx = Context(as_of=query.as_of, loss_date=query.loss_date, intimation_date=query.intimation_date,
                      city=query.city, region=query.region, cause=query.claim_cause,
                      named_docs=frozenset(d.upper().replace("-", "/") for d in DOC_ID.findall(question or "")))
        primary = [h.chunk for h in hits if h.chunk.metadata.status != "unavailable"][:k]
        unavailable = [h.chunk for h in hits[:k + 2] if h.chunk.metadata.status == "unavailable"]
        hit_rank = {h.chunk.chunk_id: i for i, h in enumerate(hits)}
        evidence, trace, unav2 = resolve(primary, ctx, self.graph)
        # sibling pull: a short document (circular, memo, addendum, letter) comes in whole, e.g. an addendum whose
        # rate table was OCR'd from an image into a different chunk than the paragraph that matched
        by_file: dict[str, list[Chunk]] = {}
        for c in self.chunks:
            by_file.setdefault(c.metadata.source_file, []).append(c)
        for c in list(evidence):
            sib = by_file.get(c.metadata.source_file, [])
            if 1 < len(sib) <= 6 and c.metadata.document_role in ("rate_card", "customer_letter", "field_note",
                                                                   "customer_chat"):
                for s in sib:
                    if s not in evidence and allowed(s, query)[0] and len(evidence) < k + 6:
                        evidence.append(s)
        # parent pull: a table row brings its table heading section along
        for c in list(evidence):
            if c.metadata.parent_id and c.metadata.parent_id in self.graph.by_id:
                p = self.graph.by_id[c.metadata.parent_id]
                if p not in evidence and len(evidence) < k + 4:
                    evidence.append(p)
        by_id = {h.chunk.chunk_id: h for h in hits}
        results = [by_id.get(c.chunk_id) or RetrievalResult(chunk=c, score=0.0, reason="resolver") for c in evidence]
        results = [replace(r, chunk=mask_for_role(r.chunk, query.user_role)) for r in results[: k + 6]]
        unav = {c.chunk_id: c for c in unavailable + unav2}
        return EvidenceSet(
            chunks=results,
            citations=list(dict.fromkeys(r.chunk.citation for r in results)),
            resolver_trace=trace,
            unavailable_sources=[{"source": c.metadata.source_file, "reason": dict(c.metadata.null_reasons).get("text", "unreadable"),
                                  "claim_no": c.metadata.claim_no or "", "rank": hit_rank.get(c.chunk_id, 99)}
                                 for c in unav.values()],
        )


# ---------------------------------------------------------------- build / load
def _manifest(data_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(Path(__file__).parent.glob("*.py")):
        h.update(p.read_bytes())
    for root in (data_dir / "documents", ROOT / "derived"):
        for f in sorted(p for p in root.rglob("*") if p.is_file()):
            st = f.stat()
            h.update(f"{f.name}|{st.st_size}|{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


def build_index(data_dir: Path, with_dense: bool = True) -> tuple[list[Chunk], DenseIndex | None]:
    chunks = ingest_data_room(IngestionConfig(data_dir))
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "chunks.jsonl").write_text("\n".join(json.dumps(c.to_dict(), ensure_ascii=False) for c in chunks), encoding="utf-8")
    build_graph(chunks).save(INDEX_DIR / "relations.json")
    dense = None
    if with_dense and os.environ.get("RAG_DENSE", "1") != "0":
        dense = DenseIndex(INDEX_DIR / "qdrant")
        dense.build(chunks)
        if dense.client:
            dense.client.close()
    (INDEX_DIR / "manifest.json").write_text(json.dumps({"hash": _manifest(data_dir), "chunks": len(chunks),
                                                         "dense": bool(dense and dense.ok), "embed_model": EMBED_MODEL}))
    return chunks, dense


_lock = threading.Lock()
_retriever: HybridRetriever | None = None


def get_hybrid(data_dir: Path | None = None) -> HybridRetriever:
    """Load the persisted index (building it if missing or stale), then add runtime-only SIU chunks."""
    global _retriever
    with _lock:
        if _retriever is not None:
            return _retriever
        from app.core.config import DATA_DIR
        data_dir = data_dir or DATA_DIR
        man = INDEX_DIR / "manifest.json"
        fresh = man.exists() and json.loads(man.read_text()).get("hash") == _manifest(data_dir)
        if not fresh:
            build_index(data_dir)
        chunks = [Chunk.from_dict(json.loads(l)) for l in (INDEX_DIR / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        dense = None
        if os.environ.get("RAG_DENSE", "1") != "0":
            dense = DenseIndex(INDEX_DIR / "qdrant")
            meta = json.loads(man.read_text())
            if not (meta.get("dense") and dense.load()):
                # a failed dense build (e.g. the store was locked) must not stick: rebuild it now
                if dense.client:
                    dense.client.close()
                if dense.build(chunks):
                    meta["dense"] = True
                    man.write_text(json.dumps(meta))
        r = HybridRetriever(chunks, dense=dense)
        # SIU: decrypt at runtime only when the password is configured; replaces its 'unavailable' placeholder.
        if os.environ.get("SIU_PDF_PASSWORD"):
            siu = next((p for p in (data_dir / "documents").glob("23_SIU*.pdf")), None)
            if siu:
                extra = ingest_file(siu, IngestionConfig(data_dir, include_secrets=True), data_dir / "documents")
                if extra and extra[0].metadata.status != "unavailable":
                    # Replace the placeholder in place: Qdrant point ids are list positions and must not shift.
                    at = next((i for i, c in enumerate(r.chunks) if c.metadata.source_file == siu.name), None)
                    if at is not None:
                        r.chunks[at] = extra[0]
                        extra = extra[1:]
                    r.add_chunks(extra)
        log.info(json.dumps({"rag_index": {"chunks": len(r.chunks), "dense": bool(dense and dense.ok)}}))
        _retriever = r
        return r


def retrieve(question: str, query: RetrievalQuery, k: int = 6) -> EvidenceSet:
    return get_hybrid().retrieve(question, query, k)
