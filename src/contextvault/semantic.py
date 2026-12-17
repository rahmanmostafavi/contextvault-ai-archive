"""Optional local embedding-based semantic search for ContextVault archives."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
from sentence_transformers import SentenceTransformer

from contextvault.storage import SearchResult

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def semantic_search(
    database: Path,
    query: str,
    *,
    limit: int = 20,
    model_name: str = DEFAULT_MODEL,
) -> list[SearchResult]:
    """Search messages by semantic similarity; model and embeddings stay local after download."""
    if not query.strip():
        return []
    if not 1 <= limit <= 500:
        raise ValueError("Search limit must be between 1 and 500.")
    model = SentenceTransformer(model_name)
    with closing(sqlite3.connect(database, timeout=10)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS semantic_embeddings (
                message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                content_hash TEXT NOT NULL,
                vector BLOB NOT NULL,
                dimensions INTEGER NOT NULL
            )"""
        )
        rows = connection.execute(
            """SELECT m.id, m.content, m.role, m.created_at, c.external_id AS conversation_id,
                      c.source, c.title
               FROM messages m JOIN conversations c ON c.id = m.conversation_id
               WHERE trim(m.content) <> ''"""
        ).fetchall()
        if not rows:
            return []
        cached = {
            row["message_id"]: row
            for row in connection.execute(
                "SELECT message_id, content_hash, vector, dimensions FROM semantic_embeddings"
            ).fetchall()
        }
        missing = []
        for row in rows:
            digest = hashlib.sha256(row["content"].encode("utf-8")).hexdigest()
            if row["id"] not in cached or cached[row["id"]]["content_hash"] != digest:
                missing.append((row, digest))
        if missing:
            vectors = model.encode(
                [row["content"] for row, _digest in missing],
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=len(missing) > 32,
            ).astype(np.float32)
            connection.executemany(
                """INSERT INTO semantic_embeddings(message_id, content_hash, vector, dimensions)
                   VALUES (?, ?, ?, ?) ON CONFLICT(message_id) DO UPDATE SET
                   content_hash=excluded.content_hash, vector=excluded.vector,
                   dimensions=excluded.dimensions""",
                [
                    (row["id"], digest, vector.tobytes(), int(vector.size))
                    for (row, digest), vector in zip(missing, vectors, strict=True)
                ],
            )
        active_ids = {row["id"] for row in rows}
        connection.executemany(
            "DELETE FROM semantic_embeddings WHERE message_id = ?",
            [(message_id,) for message_id in cached if message_id not in active_ids],
        )
        query_vector = model.encode(
            query, normalize_embeddings=True, convert_to_numpy=True
        ).astype(np.float32)
        vectors = []
        for row in rows:
            record = connection.execute(
                "SELECT vector, dimensions FROM semantic_embeddings WHERE message_id = ?",
                (row["id"],),
            ).fetchone()
            if record["dimensions"] != query_vector.size:
                continue
            vector = np.frombuffer(record["vector"], dtype=np.float32)
            vectors.append((float(np.dot(query_vector, vector)), row))
    vectors.sort(key=lambda pair: pair[0], reverse=True)
    return [SearchResult(**{key: row[key] for key in SearchResult.__dataclass_fields__})
            for _score, row in vectors[:limit]]
