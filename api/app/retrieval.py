from __future__ import annotations

import re
from pathlib import Path

from rank_bm25 import BM25Okapi
from langsmith import traceable

from .contracts import ClauseHit
from .policy_store import PostgresPolicyStore


class ClauseIndex:
    def __init__(self, data_dir: Path) -> None:
        self.semantic_store: PostgresPolicyStore | None = None
        self._chunks: list[dict[str, str]] = []
        wording_dir = data_dir / "policy_wordings"
        if not wording_dir.exists():
            return
        for file in sorted(wording_dir.glob("*.md")):
            product = file.stem
            text = file.read_text(encoding="utf-8")
            matches = list(re.finditer(r"^## ([A-Z]+-\d+\.\d+) ([^\n]+)\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL))
            for match in matches:
                self._chunks.append({"clause_id":match.group(1),"title":match.group(2).strip(),"product":product,"text":match.group(3).strip()})
        tokens = [re.findall(r"[a-z0-9]+", chunk["text"].lower()) for chunk in self._chunks]
        self._bm25 = BM25Okapi(tokens) if tokens else None

    def _decompose(self, query: str) -> list[str]:
        lowered = query.lower()
        subqueries = [f"coverage required documents {query}"]
        if any(term in lowered for term in ("learner", "beer", "delivery", "ride-hailing", "uber", "driving")):
            subqueries.append("MOTOR exclusions driver licence alcohol commercial use")
        subqueries.append("deductible depreciation settlement sum insured")
        return subqueries

    @traceable(name="claimsense.retrieval.hybrid", run_type="retriever")
    async def search_clauses(
        self,
        query: str,
        product: str | None = None,
        k: int = 5,
        use_semantic: bool = True,
    ) -> list[ClauseHit]:
        allowed = {"GENERAL", product} if product else None
        candidates = [chunk for chunk in self._chunks if allowed is None or chunk["product"] in allowed]
        if not candidates:
            return []

        rrf: dict[str, float] = {}
        positions: dict[str, dict[str, str]] = {}
        subqueries = self._decompose(query)
        if self._bm25 is not None:
            for subquery in subqueries:
                terms = re.findall(r"[a-z0-9]+", subquery.lower())
                raw_scores = self._bm25.get_scores(terms)
                ranked = sorted(
                    [(float(score), chunk) for chunk, score in zip(self._chunks, raw_scores) if chunk in candidates],
                    key=lambda pair: pair[0], reverse=True,
                )[:12]
                for rank, (_, chunk) in enumerate(ranked, start=1):
                    clause_id = chunk["clause_id"]
                    rrf[clause_id] = rrf.get(clause_id, 0.0) + 1.0 / (60.0 + rank)
                    positions[clause_id] = chunk

        if self.semantic_store is not None and use_semantic:
            try:
                semantic_hits = await self.semantic_store.search(query, product, limit=12)
                for rank, hit in enumerate(semantic_hits, start=1):
                    clause_id = str(hit["clause_id"])
                    rrf[clause_id] = rrf.get(clause_id, 0.0) + 1.0 / (60.0 + rank)
                    positions[clause_id] = {
                        "clause_id": clause_id,
                        "title": str(hit["title"]),
                        "product": str(hit["product"]),
                        "text": str(hit["text"]),
                    }
            except Exception:
                # Keep BM25 available if PostgreSQL or the embedding endpoint is temporarily unavailable.
                pass

        if not rrf:
            ranked_chunks = candidates[:k]
        else:
            ranked_chunks = [positions[clause_id] for clause_id, _ in sorted(rrf.items(), key=lambda item: item[1], reverse=True)][:12]

        query_terms = set(re.findall(r"[a-z0-9]+", query.lower()))
        reranked: list[tuple[float, dict[str, str]]] = []
        for chunk in ranked_chunks:
            text = f"{chunk['clause_id']} {chunk['title']} {chunk['text']}".lower()
            chunk_terms = set(re.findall(r"[a-z0-9]+", text))
            overlap = len(query_terms & chunk_terms) / max(len(query_terms), 1)
            id_bonus = 0.25 if any(token in text for token in query_terms if token in chunk["clause_id"].lower()) else 0.0
            reranked.append((overlap + id_bonus, chunk))

        reranked.sort(key=lambda pair: pair[0], reverse=True)
        hits: list[ClauseHit] = []
        for rerank_score, chunk in reranked[:k]:
            rrf_score = rrf.get(chunk["clause_id"], 0.0)
            hits.append(ClauseHit(**chunk, score=rerank_score, rrf_score=rrf_score, rerank_score=rerank_score))
        return hits

    async def search_by_ids(self, clause_ids: list[str], product: str | None = None) -> list[ClauseHit]:
        clause_set = set(clause_ids)
        return [
            ClauseHit(**chunk, score=1.0, rrf_score=1.0, rerank_score=1.0)
            for chunk in self._chunks
            if chunk["clause_id"] in clause_set
            and (product is None or chunk["product"] in {"GENERAL", product})
        ]
