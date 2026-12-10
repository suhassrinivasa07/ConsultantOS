"""Hybrid retriever combining ChromaDB vector search and BM25 keyword search via RRF."""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from rank_bm25 import BM25Okapi

from app.db import KnowledgeDatabase
from app.models import ArticleChunk

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "in", "is", "it", "my", "of", "on", "or",
    "the", "this", "to", "what", "when", "where", "which", "who", "will", "with",
}


def tokenize_for_bm25(text: str) -> list[str]:
    """Lowercase alphanumeric tokenization removing ultra-common stopwords."""
    tokens = TOKEN_PATTERN.findall(text.lower())
    filtered = [t for t in tokens if t not in STOPWORDS and len(t) > 1]
    return filtered or tokens


class HashedTrigramEmbeddingFunction(EmbeddingFunction[Documents]):
    """Deterministic zero-download local embedding function for tests and offline fallback."""

    def __init__(self, dim: int = 256) -> None:
        self._dim = dim

    @staticmethod
    def name() -> str:
        return "hashed_trigram_256"

    def get_config(self) -> dict[str, Any]:
        return {"dim": self._dim}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> HashedTrigramEmbeddingFunction:
        return HashedTrigramEmbeddingFunction(dim=int(config.get("dim", 256)))

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002 - Chroma API signature
        vectors: list[list[float]] = []
        for doc in input:
            vec = [0.0] * self._dim
            tokens = tokenize_for_bm25(doc)
            for tok in tokens:
                idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self._dim
                vec[idx] += 1.0
                if len(tok) >= 3:
                    for i in range(len(tok) - 2):
                        tri = tok[i : i + 3]
                        t_idx = int(hashlib.md5(tri.encode("utf-8")).hexdigest(), 16) % self._dim
                        vec[t_idx] += 0.35
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


@dataclass(frozen=True)
class RetrievedChunk:
    """Single ranked retrieval hit with both RRF and signal-level scores."""

    chunk: ArticleChunk
    score: float
    bm25_score: float
    vector_distance: float | None


class HybridRetriever:
    """Maintains synchronized ChromaDB + BM25 indexes over active Knowledge Brain chunks."""

    def __init__(
        self,
        db: KnowledgeDatabase,
        chroma_dir: Path,
        *,
        embedding_function: EmbeddingFunction[Documents] | None = None,
    ) -> None:
        self.db = db
        self.chroma_dir = chroma_dir
        self._embedding_function = embedding_function
        self._client: Any = None
        self._collection: Any = None
        self._chunks: list[ArticleChunk] = []
        self._chunk_by_id: dict[str, ArticleChunk] = {}
        self._bm25: BM25Okapi | None = None
        self._lock = asyncio.Lock()

    def _init_chroma_sync(self) -> None:
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self.chroma_dir))
        ef = self._embedding_function
        if ef is None and os.environ.get("TASK1_EMBEDDING_BACKEND", "hashed").lower() != "onnx":
            ef = HashedTrigramEmbeddingFunction()
        kwargs: dict[str, Any] = {
            "name": "knowledge_chunks",
            "metadata": {"hnsw:space": "cosine"},
        }
        if ef is not None:
            kwargs["embedding_function"] = ef
        self._collection = self._client.get_or_create_collection(**kwargs)

    async def initialize(self) -> None:
        """Open ChromaDB persistent collection and load BM25 index from SQLite."""
        await asyncio.to_thread(self._init_chroma_sync)
        await self.rebuild_bm25()

    async def rebuild_bm25(self) -> None:
        """Reload active chunks from SQLite and rebuild the in-memory BM25 index."""
        async with self._lock:
            chunks = await self.db.list_active_chunks()
            self._chunks = chunks
            self._chunk_by_id = {c.chunk_id: c for c in chunks}
            if chunks:
                corpus = [tokenize_for_bm25(c.text) for c in chunks]
                self._bm25 = BM25Okapi(corpus)
            else:
                self._bm25 = None

    async def index_article_chunks(self, article_id: str, chunks: list[ArticleChunk]) -> None:
        """Replace an article's (or escalation memory's) chunks in SQLite, ChromaDB, and BM25."""
        await self.db.replace_article_chunks(article_id, chunks)

        def _sync_chroma() -> None:
            assert self._collection is not None
            self._collection.delete(where={"article_id": article_id})
            if chunks:
                self._collection.upsert(
                    ids=[c.chunk_id for c in chunks],
                    documents=[c.text for c in chunks],
                    metadatas=[
                        {
                            "article_id": c.article_id,
                            "url": c.url,
                            "title": c.title,
                            "section_heading": c.section_heading,
                            "source_type": c.source_type,
                        }
                        for c in chunks
                    ],
                )

        await asyncio.to_thread(_sync_chroma)
        await self.rebuild_bm25()

    async def remove_articles(self, article_ids: list[str]) -> None:
        """Purge soft-deleted articles from SQLite chunks, ChromaDB, and BM25."""
        if not article_ids:
            return
        await self.db.delete_chunks_for_articles(article_ids)

        def _delete_chroma() -> None:
            assert self._collection is not None
            for aid in article_ids:
                self._collection.delete(where={"article_id": aid})

        await asyncio.to_thread(_delete_chroma)
        await self.rebuild_bm25()

    async def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        """Run hybrid BM25 + ChromaDB retrieval fused with Reciprocal Rank Fusion (RRF)."""
        if not self._chunks or self._bm25 is None:
            return []

        q_tokens = tokenize_for_bm25(query)
        bm25_scores = self._bm25.get_scores(q_tokens) if q_tokens else [0.0] * len(self._chunks)

        # Rank BM25 hits (only positive BM25 scores get lexical rank credit).
        bm25_ranked = sorted(
            [
                (self._chunks[i].chunk_id, float(bm25_scores[i]))
                for i in range(len(self._chunks))
                if bm25_scores[i] > 0
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        bm25_rank_map = {cid: rank + 1 for rank, (cid, _) in enumerate(bm25_ranked)}
        bm25_score_map = {self._chunks[i].chunk_id: float(bm25_scores[i]) for i in range(len(self._chunks))}

        # Query ChromaDB vector index.
        n_results = min(max(top_k * 3, 10), len(self._chunks))

        def _query_chroma() -> dict[str, Any]:
            assert self._collection is not None
            return self._collection.query(query_texts=[query], n_results=n_results)

        vec_res = await asyncio.to_thread(_query_chroma)
        vec_ids: list[str] = (vec_res.get("ids") or [[]])[0]
        vec_dists: list[float] = (vec_res.get("distances") or [[]])[0]

        vec_rank_map: dict[str, int] = {}
        vec_dist_map: dict[str, float] = {}
        for rank, cid in enumerate(vec_ids):
            if cid in self._chunk_by_id:
                vec_rank_map[cid] = rank + 1
                if rank < len(vec_dists):
                    vec_dist_map[cid] = float(vec_dists[rank])

        # Reciprocal Rank Fusion (RRF, k=60).
        rrf_k = 60.0
        candidate_ids = set(bm25_rank_map.keys()) | set(vec_rank_map.keys())
        fused: list[RetrievedChunk] = []
        for cid in candidate_ids:
            chunk = self._chunk_by_id.get(cid)
            if chunk is None:
                continue
            score = 0.0
            if cid in vec_rank_map:
                score += 1.0 / (rrf_k + vec_rank_map[cid])
            if cid in bm25_rank_map:
                score += 1.0 / (rrf_k + bm25_rank_map[cid])
            fused.append(
                RetrievedChunk(
                    chunk=chunk,
                    score=round(score, 6),
                    bm25_score=round(bm25_score_map.get(cid, 0.0), 4),
                    vector_distance=vec_dist_map.get(cid),
                )
            )

        fused.sort(key=lambda item: item.score, reverse=True)
        return fused[:top_k]
