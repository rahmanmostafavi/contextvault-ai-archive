"""Transactional SQLite storage and full-text search for ContextVault."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contextvault.models import Conversation

_SCHEMA_VERSION = 1


@dataclass(slots=True, frozen=True)
class ConversationSummary:
    database_id: int
    external_id: str
    source: str
    title: str
    created_at: str | None
    updated_at: str | None
    message_count: int


@dataclass(slots=True, frozen=True)
class StoredMessage:
    role: str
    content: str
    created_at: str | None
    attachments: list[str]


@dataclass(slots=True, frozen=True)
class SearchResult:
    conversation_id: str
    source: str
    title: str
    role: str
    content: str
    created_at: str | None


class ArchiveStore:
    """Persist normalized conversations in a local SQLite database."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > _SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema version {version} is newer than supported "
                    f"version {_SCHEMA_VERSION}."
                )
            if version == 0:
                connection.executescript(
                    """
                    CREATE TABLE conversations (
                        id INTEGER PRIMARY KEY,
                        source TEXT NOT NULL,
                        external_id TEXT NOT NULL,
                        title TEXT NOT NULL,
                        created_at TEXT,
                        updated_at TEXT,
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(source, external_id)
                    );

                    CREATE TABLE messages (
                        id INTEGER PRIMARY KEY,
                        conversation_id INTEGER NOT NULL
                            REFERENCES conversations(id) ON DELETE CASCADE,
                        ordinal INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        created_at TEXT,
                        attachments_json TEXT NOT NULL DEFAULT '[]',
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        UNIQUE(conversation_id, ordinal)
                    );

                    CREATE INDEX idx_messages_conversation
                        ON messages(conversation_id, ordinal);
                    CREATE INDEX idx_conversations_source
                        ON conversations(source);

                    CREATE VIRTUAL TABLE message_search USING fts5(
                        title, role, content,
                        conversation_id UNINDEXED,
                        message_id UNINDEXED,
                        source UNINDEXED,
                        tokenize='unicode61'
                    );

                    PRAGMA user_version = 1;
                    """
                )

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)

    def import_conversations(self, conversations: Iterable[Conversation]) -> int:
        """Insert or replace conversations atomically; return imported conversation count."""
        items = list(conversations)
        with self._connection() as connection:
            for conversation in items:
                connection.execute(
                    """
                    INSERT INTO conversations
                        (source, external_id, title, created_at, updated_at, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, external_id) DO UPDATE SET
                        title = excluded.title,
                        created_at = excluded.created_at,
                        updated_at = excluded.updated_at,
                        metadata_json = excluded.metadata_json,
                        imported_at = CURRENT_TIMESTAMP
                    """,
                    (
                        conversation.source,
                        conversation.conversation_id,
                        conversation.title,
                        conversation.created_at,
                        conversation.updated_at,
                        self._json(conversation.metadata),
                    ),
                )
                row = connection.execute(
                    "SELECT id FROM conversations WHERE source = ? AND external_id = ?",
                    (conversation.source, conversation.conversation_id),
                ).fetchone()
                db_conversation_id = row["id"]
                old_messages = connection.execute(
                    "SELECT id FROM messages WHERE conversation_id = ?",
                    (db_conversation_id,),
                ).fetchall()
                if old_messages:
                    connection.executemany(
                        "DELETE FROM message_search WHERE message_id = ?",
                        [(str(message["id"]),) for message in old_messages],
                    )
                connection.execute(
                    "DELETE FROM messages WHERE conversation_id = ?",
                    (db_conversation_id,),
                )
                for ordinal, message in enumerate(conversation.messages):
                    cursor = connection.execute(
                        """
                        INSERT INTO messages
                            (conversation_id, ordinal, role, content, created_at,
                             attachments_json, metadata_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            db_conversation_id,
                            ordinal,
                            message.role,
                            message.content,
                            message.created_at,
                            self._json(message.attachments),
                            self._json(message.metadata),
                        ),
                    )
                    connection.execute(
                        """
                        INSERT INTO message_search
                            (title, role, content, conversation_id, message_id, source)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            conversation.title,
                            message.role,
                            message.content,
                            str(db_conversation_id),
                            str(cursor.lastrowid),
                            conversation.source,
                        ),
                    )
        return len(items)

    def search(self, query: str, limit: int = 50) -> list[SearchResult]:
        """Search message text using SQLite FTS5; newest matching messages appear first."""
        if not query.strip():
            return []
        if not 1 <= limit <= 500:
            raise ValueError("Search limit must be between 1 and 500.")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT c.external_id AS conversation_id, c.source, c.title,
                       m.role, m.content, m.created_at
                FROM message_search AS s
                JOIN messages AS m ON m.id = CAST(s.message_id AS INTEGER)
                JOIN conversations AS c ON c.id = m.conversation_id
                WHERE message_search MATCH ?
                ORDER BY bm25(message_search), c.updated_at DESC, m.ordinal
                LIMIT ?
                """,
                (query, limit),
            ).fetchall()
        return [SearchResult(**dict(row)) for row in rows]


    def verify(self) -> list[str]:
        """Check SQLite integrity, foreign keys, and FTS5 index consistency."""
        issues: list[str] = []
        with self._connection() as connection:
            integrity = [
                row[0] for row in connection.execute("PRAGMA integrity_check").fetchall()
            ]
            if integrity != ["ok"]:
                issues.extend(f"SQLite integrity: {result}" for result in integrity)

            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_keys:
                issues.append(f"Foreign-key violations: {len(foreign_keys)}")

            orphaned_index_rows = connection.execute(
                """
                SELECT COUNT(*)
                FROM message_search AS s
                LEFT JOIN messages AS m ON m.id = CAST(s.message_id AS INTEGER)
                WHERE m.id IS NULL
                """
            ).fetchone()[0]
            missing_index_rows = connection.execute(
                """
                SELECT COUNT(*)
                FROM messages AS m
                LEFT JOIN message_search AS s
                    ON CAST(s.message_id AS INTEGER) = m.id
                WHERE s.rowid IS NULL
                """
            ).fetchone()[0]
            if orphaned_index_rows:
                issues.append(f"Orphaned full-text index entries: {orphaned_index_rows}")
            if missing_index_rows:
                issues.append(f"Messages missing from full-text index: {missing_index_rows}")

            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version != _SCHEMA_VERSION:
                issues.append(
                    f"Unexpected database schema version: {version}; "
                    f"expected {_SCHEMA_VERSION}"
                )
        return issues

    def list_conversations(self, limit: int = 500) -> list[ConversationSummary]:
        """Return recent conversations with message counts."""
        if not 1 <= limit <= 5000:
            raise ValueError("Conversation limit must be between 1 and 5000.")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT c.id AS database_id, c.external_id, c.source, c.title,
                       c.created_at, c.updated_at, COUNT(m.id) AS message_count
                FROM conversations AS c
                LEFT JOIN messages AS m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY COALESCE(c.updated_at, c.created_at, c.imported_at) DESC,
                         c.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [ConversationSummary(**dict(row)) for row in rows]

    def get_conversation(self, database_id: int) -> tuple[ConversationSummary, list[StoredMessage]] | None:
        """Fetch one conversation and its messages in their original order."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT c.id AS database_id, c.external_id, c.source, c.title,
                       c.created_at, c.updated_at, COUNT(m.id) AS message_count
                FROM conversations AS c
                LEFT JOIN messages AS m ON m.conversation_id = c.id
                WHERE c.id = ?
                GROUP BY c.id
                """,
                (database_id,),
            ).fetchone()
            if row is None:
                return None
            messages = connection.execute(
                """
                SELECT role, content, created_at, attachments_json
                FROM messages
                WHERE conversation_id = ?
                ORDER BY ordinal
                """,
                (database_id,),
            ).fetchall()
        summary = ConversationSummary(**dict(row))
        stored = [
            StoredMessage(
                role=item["role"],
                content=item["content"],
                created_at=item["created_at"],
                attachments=json.loads(item["attachments_json"]),
            )
            for item in messages
        ]
        return summary, stored

    def get_conversation_by_external_id(
        self, source: str, external_id: str
    ) -> tuple[ConversationSummary, list[StoredMessage]] | None:
        """Fetch a conversation using its platform and original export ID."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id FROM conversations WHERE source = ? AND external_id = ?",
                (source, external_id),
            ).fetchone()
        if row is None:
            return None
        return self.get_conversation(row["id"])

    def counts(self) -> tuple[int, int]:
        """Return (conversation_count, message_count)."""
        with self._connection() as connection:
            conversations = connection.execute(
                "SELECT COUNT(*) FROM conversations"
            ).fetchone()[0]
            messages = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        return conversations, messages
