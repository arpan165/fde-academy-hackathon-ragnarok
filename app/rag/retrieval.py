from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable

try:
    from rank_bm25 import BM25Okapi
except ImportError:  # pragma: no cover - dependency is supplied in app/requirements.txt
    class BM25Okapi:  # small deterministic fallback for ingestion smoke tests
        def __init__(self, corpus):
            self.corpus = corpus

        def get_scores(self, query_tokens):
            query = set(query_tokens)
            return [float(len(query.intersection(set(tokens)))) for tokens in self.corpus]

from .models import Chunk, RetrievalQuery, RetrievalResult


_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_BAD_STATUSES = {"draft", "proposed", "withdrawn", "superseded", "foreign", "stale", "under_review"}


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _date_in_range(value: str | None, query_date: date) -> bool:
    if not value:
        return True


def _effective_to_allows(value: str | None, query_date: date) -> bool:
    if not value:
        return True
    try:
        return query_date <= date.fromisoformat(value)
    except ValueError:
        return True
    try:
        return date.fromisoformat(value) <= query_date
    except ValueError:
        return True


class HybridRetriever:
    """Metadata-first lexical retrieval with pluggable semantic/rerank hooks."""

    def __init__(
        self,
        chunks: Iterable[Chunk],
        embedder: Callable[[str], list[float]] | None = None,
        reranker: Callable[[str, list[Chunk]], list[float]] | None = None,
    ) -> None:
        self.chunks = list(chunks)
        self.embedder = embedder
        self.reranker = reranker
        self.bm25 = BM25Okapi([_tokens(chunk.text) for chunk in self.chunks]) if self.chunks else None

    @staticmethod
    def _allowed(chunk: Chunk, query: RetrievalQuery) -> bool:
        meta = chunk.metadata
        if meta.status in _BAD_STATUSES and not query.include_drafts:
            return False
        if meta.access_class == "restricted" and not query.include_restricted:
            return False
        if query.document_roles and meta.document_role not in query.document_roles:
            return False
        if query.policy_version and meta.policy_version and meta.policy_version.lower() != query.policy_version.lower():
            return False
        if query.city and meta.city and meta.city.lower() != query.city.lower():
            return False
        if query.region and meta.region and meta.region.lower() != query.region.lower():
            return False
        if query.claim_cause and meta.claim_cause and meta.claim_cause.lower() != query.claim_cause.lower():
            return False
        if query.claim_no and meta.claim_no and meta.claim_no.upper() != query.claim_no.upper():
            return False
        if query.policy_no and meta.policy_no and meta.policy_no.upper() != query.policy_no.upper():
            return False
        if query.garage_id and meta.garage_id and meta.garage_id.upper() != query.garage_id.upper():
            return False
        if not _date_in_range(meta.effective_from, query.as_of):
            return False
        if not _effective_to_allows(meta.effective_to, query.as_of):
            return False
        return True

    def search(self, query: RetrievalQuery, top_k: int = 8) -> list[RetrievalResult]:
        if not self.chunks or not self.bm25:
            return []
        scores = self.bm25.get_scores(_tokens(query.text))
        candidates = [
            (index, float(score))
            for index, score in enumerate(scores)
            if self._allowed(self.chunks[index], query)
        ]
        candidates.sort(key=lambda item: item[1], reverse=True)
        candidates = candidates[: max(top_k * 4, 20)]
        selected = [self.chunks[index] for index, _ in candidates]
        rerank_scores = self.reranker(query.text, selected) if self.reranker else None
        results = []
        for rank, ((index, lexical), chunk) in enumerate(zip(candidates, selected)):
            rerank = float(rerank_scores[rank]) if rerank_scores else 0.0
            score = rerank if rerank_scores else lexical
            results.append(RetrievalResult(
                chunk=chunk,
                score=score,
                lexical_score=lexical,
                rerank_score=rerank,
                reason="metadata-filtered lexical retrieval" + (" + reranker" if rerank_scores else ""),
            ))
        results.sort(key=lambda result: result.score, reverse=True)
        return results[:top_k]
