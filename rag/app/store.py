from collections.abc import Sequence
from typing import Any
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]


SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS rag_documents (
    id UUID PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS rag_chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR({dimensions}) NOT NULL,
    search_vector TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('simple', content)
    ) STORED,
    UNIQUE (document_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS rag_chunks_embedding_idx
    ON rag_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS rag_chunks_search_idx
    ON rag_chunks USING gin (search_vector);
"""

SEARCH_SQL = """
WITH query AS (
    SELECT websearch_to_tsquery('simple', $2) AS tsq
), semantic AS (
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> $1::vector) AS rank
    FROM rag_chunks AS c
    ORDER BY c.embedding <=> $1::vector
    LIMIT $3
), lexical AS (
    SELECT c.id, row_number() OVER (
        ORDER BY ts_rank_cd(c.search_vector, q.tsq) DESC
    ) AS rank
    FROM rag_chunks AS c
    CROSS JOIN query AS q
    WHERE c.search_vector @@ q.tsq
    ORDER BY ts_rank_cd(c.search_vector, q.tsq) DESC
    LIMIT $3
), fused AS (
    SELECT id, 1.0 / (60 + rank) AS score FROM semantic
    UNION ALL
    SELECT id, 1.0 / (60 + rank) AS score FROM lexical
), ranked AS (
    SELECT id, sum(score) AS score FROM fused GROUP BY id
)
SELECT d.id AS document_id, d.title, c.content, ranked.score
FROM ranked
JOIN rag_chunks AS c ON c.id = ranked.id
JOIN rag_documents AS d ON d.id = c.document_id
ORDER BY ranked.score DESC
LIMIT $3
"""


class DocumentStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(
        cls, database_url: str, timeout: float, dimensions: int = 384
    ) -> "DocumentStore":
        pool = await asyncpg.create_pool(
            database_url,
            min_size=1,
            max_size=10,
            timeout=timeout,
            command_timeout=timeout,
        )
        if pool is None:
            raise RuntimeError("Could not create the PostgreSQL connection pool")
        store = cls(pool)
        try:
            async with pool.acquire() as connection:
                await connection.execute(SCHEMA.format(dimensions=dimensions))
        except BaseException:
            await pool.close()
            raise
        return store

    async def close(self) -> None:
        await self._pool.close()

    async def health(self) -> None:
        async with self._pool.acquire() as connection:
            await connection.fetchval("SELECT 1")

    async def ingest(
        self,
        document_id: UUID,
        title: str,
        chunks: Sequence[str],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("Each document chunk must have one embedding")
        async with self._pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO rag_documents (id, title) VALUES ($1, $2)
                    ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title
                    """,
                    document_id,
                    title,
                )
                await connection.execute(
                    "DELETE FROM rag_chunks WHERE document_id = $1", document_id
                )
                await connection.executemany(
                    """
                    INSERT INTO rag_chunks
                        (document_id, chunk_index, content, embedding)
                    VALUES ($1, $2, $3, $4::vector)
                    """,
                    [
                        (
                            document_id,
                            index,
                            chunk,
                            _vector_literal(embedding),
                        )
                        for index, (chunk, embedding) in enumerate(
                            zip(chunks, embeddings)
                        )
                    ],
                )
        return len(chunks)

    async def search(
        self, query: str, embedding: Sequence[float], limit: int
    ) -> list[dict[str, Any]]:
        async with self._pool.acquire() as connection:
            rows = await connection.fetch(
                SEARCH_SQL, _vector_literal(embedding), query, limit
            )
        return [
            {
                "document_id": str(row["document_id"]),
                "title": row["title"],
                "content": row["content"],
                "score": float(row["score"]),
            }
            for row in rows
        ]


def split_text(text: str, size: int, overlap: int) -> list[str]:
    if size < 1 or overlap < 0 or overlap >= size:
        raise ValueError("chunk size must be positive and overlap smaller than size")
    normalized = " ".join(text.split())
    return [
        normalized[start : start + size]
        for start in range(0, len(normalized), size - overlap)
    ]


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(str(float(value)) for value in vector) + "]"
