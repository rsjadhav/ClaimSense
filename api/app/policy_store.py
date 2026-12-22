from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)
EMBEDDING_DIMENSIONS = 1536
CHUNK_WORDS = 180
CHUNK_OVERLAP = 30


def split_clause(chunk: dict[str, str]) -> list[dict[str, Any]]:
    words = f"{chunk['title']}\n{chunk['text']}".split()
    if len(words) <= CHUNK_WORDS:
        return [{**chunk, "chunk_index": 0, "text": " ".join(words)}]
    result: list[dict[str, Any]] = []
    start = 0
    while start < len(words):
        end = min(start + CHUNK_WORDS, len(words))
        result.append({**chunk, "chunk_index": len(result), "text": " ".join(words[start:end])})
        if end == len(words):
            break
        start = end - CHUNK_OVERLAP
    return result


def _offline_embedding(text: str) -> list[float]:
    values = [0.0] * EMBEDDING_DIMENSIONS
    for token in re.findall(r"[a-z0-9]+", text.lower()):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "little") % EMBEDDING_DIMENSIONS
        values[index] += 1.0 if digest[4] & 1 else -1.0
    norm = sum(value * value for value in values) ** 0.5 or 1.0
    return [value / norm for value in values]


class PostgresPolicyStore:
    def __init__(
        self,
        database_url: str,
        openai_api_key: str | None = None,
        embedding_model: str = "text-embedding-3-small",
        usage_callback: Callable[[str, int], Awaitable[None]] | None = None,
        timeout_seconds: float = 30,
        max_retries: int = 3,
    ) -> None:
        self.database_url = database_url
        self.embedding_model = embedding_model
        self.usage_callback = usage_callback
        self.client = AsyncOpenAI(
            api_key=openai_api_key,
            timeout=timeout_seconds,
            max_retries=max_retries,
        ) if openai_api_key else None
        self.pool: asyncpg.Pool | None = None
        self._embedding_semaphore = asyncio.Semaphore(4)

    async def open(self) -> None:
        self.pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=8, command_timeout=30)
        async with self.pool.acquire() as connection:
            await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            await connection.execute("""
                CREATE TABLE IF NOT EXISTS policy_chunks (
                    clause_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    product TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding vector(1536) NOT NULL,
                    embedding_source TEXT NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (clause_id, chunk_index)
                )
            """)
            await connection.execute("CREATE INDEX IF NOT EXISTS policy_chunks_product_idx ON policy_chunks(product)")
            await connection.execute("""
                CREATE INDEX IF NOT EXISTS policy_chunks_embedding_idx
                ON policy_chunks USING hnsw (embedding vector_cosine_ops)
            """)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            self.pool = None
        if self.client:
            await self.client.close()

    async def _embed(self, text: str) -> tuple[list[float], str]:
        if not self.client:
            return _offline_embedding(text), "offline-hash"
        async with self._embedding_semaphore:
            try:
                response = await self.client.embeddings.create(model=self.embedding_model, input=text)
            except Exception as error:
                logger.warning("Embedding service unavailable; using offline fallback: %s", type(error).__name__)
                return _offline_embedding(text), "offline-hash"
            if self.usage_callback and response.usage:
                await self.usage_callback(self.embedding_model, response.usage.prompt_tokens)
            return response.data[0].embedding, f"openai:{self.embedding_model}"

    async def index_chunks(self, source_chunks: list[dict[str, str]]) -> int:
        if not self.pool:
            raise RuntimeError("PostgreSQL policy store is not open")
        chunks = [item for source in source_chunks for item in split_clause(source)]
        desired_source = f"openai:{self.embedding_model}" if self.client else "offline-hash"
        async with self.pool.acquire() as connection:
            existing_rows = await connection.fetch("SELECT clause_id, chunk_index, content, embedding_source FROM policy_chunks")
        existing = {(row["clause_id"], row["chunk_index"]): (row["content"], row["embedding_source"]) for row in existing_rows}
        chunks_to_update = [
            chunk for chunk in chunks
            if existing.get((chunk["clause_id"], chunk["chunk_index"])) != (chunk["text"], desired_source)
        ]
        if not chunks_to_update:
            return len(chunks)
        semaphore = asyncio.Semaphore(4)

        async def embed_chunk(chunk: dict[str, Any]) -> tuple[dict[str, Any], list[float], str]:
            async with semaphore:
                vector, source = await self._embed(f"{chunk['title']}\n{chunk['text']}")
                return chunk, vector, source

        embedded = await asyncio.gather(*(embed_chunk(chunk) for chunk in chunks_to_update))
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                for chunk, vector, source in embedded:
                    vector_literal = "[" + ",".join(f"{value:.8f}" for value in vector) + "]"
                    await connection.execute("""
                        INSERT INTO policy_chunks (clause_id, chunk_index, title, product, content, embedding, embedding_source, updated_at)
                        VALUES ($1, $2, $3, $4, $5, $6::vector, $7, NOW())
                        ON CONFLICT (clause_id, chunk_index) DO UPDATE SET
                            title=EXCLUDED.title, product=EXCLUDED.product, content=EXCLUDED.content,
                            embedding=EXCLUDED.embedding, embedding_source=EXCLUDED.embedding_source, updated_at=NOW()
                    """, chunk["clause_id"], chunk["chunk_index"], chunk["title"], chunk["product"], chunk["text"], vector_literal, source)
        return len(chunks)

    async def search(self, query: str, product: str | None, limit: int = 12) -> list[dict[str, Any]]:
        if not self.pool:
            return []
        query_vector, _ = await self._embed(query)
        vector_literal = "[" + ",".join(f"{value:.8f}" for value in query_vector) + "]"
        async with self.pool.acquire() as connection:
            rows = await connection.fetch("""
                SELECT clause_id, title, product, content AS text,
                       1 - (embedding <=> $1::vector) AS similarity
                FROM policy_chunks
                WHERE ($2::text IS NULL OR product = 'GENERAL' OR product = $2)
                ORDER BY embedding <=> $1::vector
                LIMIT $3
            """, vector_literal, product, limit)
        return [dict(row) for row in rows]
