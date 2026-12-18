"""Transactional SQLite storage and full-text search for ContextVault."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contextvault.models import Conversation

_SCHEMA_VERSION = 6


@dataclass(slots=True, frozen=True)
class ImportSummary:
    added: int
    updated: int
    unchanged: int

    @property
    def processed(self) -> int:
        return self.added + self.updated + self.unchanged


@dataclass(slots=True, frozen=True)
class ConversationSummary:
    database_id: int
    external_id: str
    source: str
    title: str
    created_at: str | None
    updated_at: str | None
    message_count: int
    category: str | None = None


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


@dataclass(slots=True, frozen=True)
class AttachmentReferenceSummary:
    source: str
    conversation_id: str
    conversation_title: str
    message_ordinal: int
    reference_value: str
    display_name: str
    status: str
    linked_files: int


@dataclass(slots=True, frozen=True)
class AttachmentSummary:
    source: str
    conversation_id: str
    conversation_title: str
    message_ordinal: int
    original_name: str
    stored_name: str
    sha256: str
    mime_type: str
    size_bytes: int


@dataclass(slots=True, frozen=True)
class KnowledgeEntrySummary:
    entry_id: int
    kind: str
    title: str
    content: str
    status: str
    importance: int
    created_at: str
    updated_at: str
    source_count: int


@dataclass(slots=True, frozen=True)
class KnowledgeSourceSummary:
    source_id: int
    source: str
    external_id: str
    conversation_title: str
    message_ordinal: int | None
    message_role: str | None
    message_excerpt: str | None
    status: str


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
                        category TEXT,
                        created_at TEXT,
                        updated_at TEXT,
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        content_hash TEXT,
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

                    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE);
                    CREATE TABLE conversation_tags (
                        conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                        PRIMARY KEY(conversation_id, tag_id)
                    );
                    CREATE INDEX idx_conversations_category ON conversations(category);
                    PRAGMA user_version = 3;
                    """
                )
            elif version == 1:
                connection.executescript(
                    """
                    ALTER TABLE conversations ADD COLUMN category TEXT;
                    ALTER TABLE conversations ADD COLUMN content_hash TEXT;
                    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE);
                    CREATE TABLE conversation_tags (
                        conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                        PRIMARY KEY(conversation_id, tag_id)
                    );
                    CREATE INDEX idx_conversations_category ON conversations(category);
                    PRAGMA user_version = 3;
                    """
                )
            elif version == 2:
                connection.execute("ALTER TABLE conversations ADD COLUMN content_hash TEXT")
                connection.execute("PRAGMA user_version = 3")

            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if current_version == 3:
                connection.executescript(
                    """
                    CREATE TABLE attachment_blobs (
                        sha256 TEXT PRIMARY KEY,
                        stored_name TEXT NOT NULL,
                        mime_type TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
                        content BLOB NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE TABLE message_attachments (
                        id INTEGER PRIMARY KEY,
                        conversation_id INTEGER NOT NULL
                            REFERENCES conversations(id) ON DELETE CASCADE,
                        message_ordinal INTEGER NOT NULL CHECK(message_ordinal >= 0),
                        sha256 TEXT NOT NULL
                            REFERENCES attachment_blobs(sha256) ON DELETE RESTRICT,
                        original_name TEXT NOT NULL,
                        UNIQUE(conversation_id, message_ordinal, sha256)
                    );
                    CREATE INDEX idx_message_attachments_conversation
                        ON message_attachments(conversation_id, message_ordinal);
                    PRAGMA user_version = 4;
                    """
                )

            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if current_version == 4:
                connection.executescript(
                    """
                    CREATE TABLE attachment_references (
                        id INTEGER PRIMARY KEY,
                        conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                        message_ordinal INTEGER NOT NULL CHECK(message_ordinal >= 0),
                        reference_value TEXT NOT NULL,
                        display_name TEXT NOT NULL,
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        UNIQUE(conversation_id, message_ordinal, reference_value)
                    );
                    CREATE INDEX idx_attachment_references_message
                        ON attachment_references(conversation_id, message_ordinal);
                    CREATE TABLE attachment_reference_blobs (
                        reference_id INTEGER NOT NULL REFERENCES attachment_references(id) ON DELETE CASCADE,
                        sha256 TEXT NOT NULL REFERENCES attachment_blobs(sha256) ON DELETE CASCADE,
                        linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY(reference_id, sha256)
                    );
                    PRAGMA user_version = 5;
                    """
                )
                rows = connection.execute(
                    """SELECT c.id AS conversation_id, c.source, m.ordinal, m.attachments_json
                       FROM conversations c JOIN messages m ON m.conversation_id = c.id"""
                ).fetchall()
                for row in rows:
                    try:
                        values = json.loads(row["attachments_json"])
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if not isinstance(values, list):
                        continue
                    for value in values:
                        if not isinstance(value, str) or not value.strip():
                            continue
                        cleaned = value.strip()
                        display = cleaned.split(":", 1)[-1] if cleaned.startswith("file_uuid:") else cleaned
                        connection.execute(
                            """INSERT OR IGNORE INTO attachment_references
                               (conversation_id, message_ordinal, reference_value, display_name)
                               VALUES (?, ?, ?, ?)""",
                            (row["conversation_id"], row["ordinal"], cleaned, display),
                        )

            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if current_version == 5:
                connection.executescript(
                    """
                    CREATE TABLE knowledge_entries (
                        id INTEGER PRIMARY KEY,
                        kind TEXT NOT NULL CHECK(kind IN ('decision', 'task', 'project', 'note', 'idea', 'event')),
                        title TEXT NOT NULL CHECK(length(trim(title)) > 0),
                        content TEXT NOT NULL CHECK(length(trim(content)) > 0),
                        status TEXT NOT NULL DEFAULT 'active'
                            CHECK(status IN ('active', 'completed', 'archived', 'superseded')),
                        importance INTEGER NOT NULL DEFAULT 3 CHECK(importance BETWEEN 1 AND 5),
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE INDEX idx_knowledge_entries_kind_status
                        ON knowledge_entries(kind, status, updated_at);
                    CREATE TABLE knowledge_sources (
                        id INTEGER PRIMARY KEY,
                        entry_id INTEGER NOT NULL REFERENCES knowledge_entries(id) ON DELETE CASCADE,
                        conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
                        source TEXT NOT NULL,
                        external_id TEXT NOT NULL,
                        conversation_title TEXT NOT NULL,
                        message_ordinal INTEGER NOT NULL DEFAULT -1 CHECK(message_ordinal >= -1),
                        message_hash TEXT,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(entry_id, source, external_id, message_ordinal)
                    );
                    CREATE INDEX idx_knowledge_sources_entry ON knowledge_sources(entry_id);
                    CREATE INDEX idx_knowledge_sources_conversation
                        ON knowledge_sources(conversation_id, message_ordinal);
                    CREATE VIRTUAL TABLE knowledge_search USING fts5(
                        title, content, kind UNINDEXED, status UNINDEXED,
                        entry_id UNINDEXED, tokenize='unicode61'
                    );
                    PRAGMA user_version = 6;
                    """
                )

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)

    @staticmethod
    def _conversation_hash(conversation: Conversation) -> str:
        payload = {
            "source": conversation.source,
            "conversation_id": conversation.conversation_id,
            "title": conversation.title,
            "created_at": conversation.created_at,
            "updated_at": conversation.updated_at,
            "metadata": conversation.metadata,
            "messages": [
                {
                    "role": message.role,
                    "content": message.content,
                    "created_at": message.created_at,
                    "attachments": message.attachments,
                    "metadata": message.metadata,
                }
                for message in conversation.messages
            ],
        }
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def import_conversations(self, conversations: Iterable[Conversation]) -> ImportSummary:
        """Import atomically and distinguish new, changed, and identical conversations."""
        items = list(conversations)
        added = updated = unchanged = 0
        with self._connection() as connection:
            for conversation in items:
                digest = self._conversation_hash(conversation)
                existing = connection.execute(
                    "SELECT id, content_hash FROM conversations WHERE source = ? AND external_id = ?",
                    (conversation.source, conversation.conversation_id),
                ).fetchone()
                if existing is not None and existing["content_hash"] == digest:
                    unchanged += 1
                    continue

                if existing is None:
                    cursor = connection.execute(
                        """
                        INSERT INTO conversations
                            (source, external_id, title, created_at, updated_at,
                             metadata_json, content_hash)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            conversation.source, conversation.conversation_id,
                            conversation.title, conversation.created_at,
                            conversation.updated_at, self._json(conversation.metadata), digest,
                        ),
                    )
                    db_conversation_id = cursor.lastrowid
                    added += 1
                else:
                    db_conversation_id = existing["id"]
                    connection.execute(
                        """
                        UPDATE conversations
                        SET title = ?, created_at = ?, updated_at = ?,
                            metadata_json = ?, content_hash = ?, imported_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            conversation.title, conversation.created_at,
                            conversation.updated_at, self._json(conversation.metadata),
                            digest, db_conversation_id,
                        ),
                    )
                    updated += 1

                old_messages = connection.execute(
                    """
                    SELECT id, ordinal, role, content
                    FROM messages WHERE conversation_id = ?
                    """,
                    (db_conversation_id,),
                ).fetchall()
                if old_messages:
                    connection.executemany(
                        "DELETE FROM message_search WHERE message_id = ?",
                        [(str(message["id"]),) for message in old_messages],
                    )
                    stale_attachment_ordinals = [
                        message["ordinal"]
                        for message in old_messages
                        if message["ordinal"] >= len(conversation.messages)
                        or (
                            message["role"],
                            message["content"],
                        )
                        != (
                            conversation.messages[message["ordinal"]].role,
                            conversation.messages[message["ordinal"]].content,
                        )
                    ]
                    connection.executemany(
                        """
                        DELETE FROM message_attachments
                        WHERE conversation_id = ? AND message_ordinal = ?
                        """,
                        [
                            (db_conversation_id, ordinal)
                            for ordinal in stale_attachment_ordinals
                        ],
                    )
                connection.execute(
                    "DELETE FROM messages WHERE conversation_id = ?", (db_conversation_id,)
                )
                connection.execute(
                    """
                    DELETE FROM attachment_blobs
                    WHERE NOT EXISTS (
                        SELECT 1 FROM message_attachments
                        WHERE message_attachments.sha256 = attachment_blobs.sha256
                    )
                    """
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
                            db_conversation_id, ordinal, message.role, message.content,
                            message.created_at, self._json(message.attachments),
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
                            conversation.title, message.role, message.content,
                            str(db_conversation_id), str(cursor.lastrowid), conversation.source,
                        ),
                    )
                    reference_values = list(dict.fromkeys(
                        value.strip() for value in message.attachments
                        if isinstance(value, str) and value.strip()
                    ))
                    for reference_value in reference_values:
                        display_name = (
                            reference_value.split(":", 1)[1]
                            if reference_value.startswith("file_uuid:")
                            else reference_value
                        )
                        connection.execute(
                            """INSERT INTO attachment_references
                               (conversation_id, message_ordinal, reference_value, display_name)
                               VALUES (?, ?, ?, ?)
                               ON CONFLICT(conversation_id, message_ordinal, reference_value)
                               DO UPDATE SET display_name = excluded.display_name""",
                            (db_conversation_id, ordinal, reference_value, display_name),
                        )
                    if reference_values:
                        placeholders = ",".join("?" for _ in reference_values)
                        connection.execute(
                            f"""DELETE FROM attachment_references
                                WHERE conversation_id = ? AND message_ordinal = ?
                                  AND reference_value NOT IN ({placeholders})""",
                            (db_conversation_id, ordinal, *reference_values),
                        )
                    else:
                        connection.execute(
                            """DELETE FROM attachment_references
                               WHERE conversation_id = ? AND message_ordinal = ?""",
                            (db_conversation_id, ordinal),
                        )
                connection.execute(
                    """DELETE FROM attachment_references
                       WHERE conversation_id = ? AND message_ordinal >= ?""",
                    (db_conversation_id, len(conversation.messages)),
                )
        return ImportSummary(added=added, updated=updated, unchanged=unchanged)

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


    @staticmethod
    def _atomic_database_copy(source_path: Path, destination: Path, overwrite: bool) -> Path:
        source_path = Path(source_path).expanduser().resolve()
        destination = Path(destination).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(f"Source database not found: {source_path}")
        if source_path == destination:
            raise ValueError("Source and destination database paths must be different.")
        if destination.exists() and not overwrite:
            raise FileExistsError(f"Destination already exists: {destination}")

        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with (
                closing(sqlite3.connect(source_path, timeout=30)) as source,
                closing(sqlite3.connect(temporary, timeout=30)) as target,
            ):
                source.backup(target)
                integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise sqlite3.DatabaseError(
                        f"Database copy failed integrity check: {integrity}"
                    )
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination

    def backup_to(self, destination: Path, *, overwrite: bool = False) -> Path:
        """Create a consistent SQLite backup, including committed WAL data."""
        return self._atomic_database_copy(self.path, destination, overwrite)

    @classmethod
    def restore_from(
        cls, backup: Path, destination: Path, *, overwrite: bool = False
    ) -> Path:
        """Restore a verified ContextVault backup using SQLite's online backup API."""
        backup = Path(backup).expanduser().resolve()
        if not backup.is_file():
            raise FileNotFoundError(f"Backup file not found: {backup}")
        if backup == Path(destination).expanduser().resolve():
            raise ValueError("Backup and destination paths must be different.")

        with closing(sqlite3.connect(
            f"file:{backup.as_posix()}?mode=ro", uri=True
        )) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if integrity != "ok":
                raise sqlite3.DatabaseError(f"Backup integrity check failed: {integrity}")
            if version != _SCHEMA_VERSION:
                raise ValueError(
                    f"Unsupported backup schema version {version}; "
                    f"expected {_SCHEMA_VERSION}."
                )
            required = {
                "conversations",
                "messages",
                "message_search",
                "attachment_blobs",
                "message_attachments",
                "knowledge_entries",
                "knowledge_sources",
                "knowledge_search",
            }
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                )
            }
            if not required.issubset(tables):
                raise ValueError("File is not a valid ContextVault archive backup.")

        return cls._atomic_database_copy(backup, destination, overwrite)


    @staticmethod
    def _safe_attachment_name(value: str) -> str:
        name = Path(value).name
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
        if not name or name in {".", ".."}:
            return "attachment"
        if name.split(".", 1)[0].upper() in {
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{index}" for index in range(1, 10)),
            *(f"LPT{index}" for index in range(1, 10)),
        }:
            name = f"_{name}"
        return name[:180]

    def add_attachment(
        self,
        source_path: Path,
        source: str,
        external_id: str,
        message_ordinal: int,
        *,
        max_size_bytes: int = 100 * 1024 * 1024,
    ) -> bool:
        """Store a file in SQLite and link it to a message. Returns False for duplicates."""
        source_path = Path(source_path).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(f"Attachment file not found: {source_path}")
        if message_ordinal < 0:
            raise ValueError("Message ordinal must be zero or greater.")
        size_bytes = source_path.stat().st_size
        if size_bytes > max_size_bytes:
            raise ValueError(
                f"Attachment exceeds the {max_size_bytes}-byte size limit."
            )
        content = source_path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        original_name = self._safe_attachment_name(source_path.name)
        suffix = Path(original_name).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
            suffix = ""
        stored_name = f"{digest}{suffix}"
        mime_type = mimetypes.guess_type(original_name)[0] or "application/octet-stream"

        with self._connection() as connection:
            conversation = connection.execute(
                "SELECT id FROM conversations WHERE source = ? AND external_id = ?",
                (source, external_id),
            ).fetchone()
            if conversation is None:
                raise ValueError(f"Conversation {source}/{external_id} does not exist.")
            exists = connection.execute(
                "SELECT 1 FROM messages WHERE conversation_id = ? AND ordinal = ?",
                (conversation["id"], message_ordinal),
            ).fetchone()
            if exists is None:
                raise ValueError(
                    f"Message ordinal {message_ordinal} does not exist in this conversation."
                )
            connection.execute(
                """
                INSERT INTO attachment_blobs
                    (sha256, stored_name, mime_type, size_bytes, content)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(sha256) DO NOTHING
                """,
                (digest, stored_name, mime_type, size_bytes, content),
            )
            cursor = connection.execute(
                """
                INSERT INTO message_attachments
                    (conversation_id, message_ordinal, sha256, original_name)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(conversation_id, message_ordinal, sha256) DO NOTHING
                """,
                (conversation["id"], message_ordinal, digest, original_name),
            )
            return cursor.rowcount > 0

    def link_attachment_to_reference(
        self,
        source_path: Path,
        source: str,
        external_id: str,
        message_ordinal: int,
        reference_value: str,
        *,
        max_size_bytes: int = 100 * 1024 * 1024,
    ) -> bool:
        """Store a binary and explicitly link it to a source-export reference."""
        reference_value = reference_value.strip()
        if not reference_value:
            raise ValueError("Attachment reference value must not be empty.")
        added = self.add_attachment(
            source_path, source, external_id, message_ordinal,
            max_size_bytes=max_size_bytes,
        )
        content_hash = hashlib.sha256(Path(source_path).read_bytes()).hexdigest()
        with self._connection() as connection:
            reference = connection.execute(
                """SELECT ar.id FROM attachment_references ar
                   JOIN conversations c ON c.id = ar.conversation_id
                   WHERE c.source = ? AND c.external_id = ?
                     AND ar.message_ordinal = ? AND ar.reference_value = ?""",
                (source, external_id, message_ordinal, reference_value),
            ).fetchone()
            if reference is None:
                raise ValueError(
                    "The selected attachment reference does not exist at this message position."
                )
            connection.execute(
                """INSERT OR IGNORE INTO attachment_reference_blobs(reference_id, sha256)
                   VALUES (?, ?)""",
                (reference["id"], content_hash),
            )
        return added

    def list_attachment_references(
        self, source: str | None = None, external_id: str | None = None
    ) -> list[AttachmentReferenceSummary]:
        """List references and their linked/missing status within the archive."""
        filters: list[str] = []
        params: list[Any] = []
        if source is not None:
            filters.append("c.source = ?")
            params.append(source)
        if external_id is not None:
            filters.append("c.external_id = ?")
            params.append(external_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self._connection() as connection:
            rows = connection.execute(
                f"""SELECT c.source, c.external_id AS conversation_id,
                           c.title AS conversation_title, ar.message_ordinal,
                           ar.reference_value, ar.display_name,
                           COUNT(arb.sha256) AS linked_files,
                           CASE WHEN COUNT(arb.sha256) > 0 THEN 'stored_linked'
                                ELSE 'referenced_missing' END AS status
                    FROM attachment_references ar
                    JOIN conversations c ON c.id = ar.conversation_id
                    LEFT JOIN attachment_reference_blobs arb ON arb.reference_id = ar.id
                    {where}
                    GROUP BY ar.id
                    ORDER BY c.id, ar.message_ordinal, ar.display_name COLLATE NOCASE""",
                params,
            ).fetchall()
        return [AttachmentReferenceSummary(**dict(row)) for row in rows]

    def list_unmatched_attachments(
        self, source: str | None = None, external_id: str | None = None
    ) -> list[AttachmentSummary]:
        """List stored binaries that have no explicit source-reference link."""
        filters: list[str] = []
        params: list[Any] = []
        if source is not None:
            filters.append("c.source = ?")
            params.append(source)
        if external_id is not None:
            filters.append("c.external_id = ?")
            params.append(external_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self._connection() as connection:
            rows = connection.execute(
                f"""SELECT c.source, c.external_id AS conversation_id,
                           c.title AS conversation_title, ma.message_ordinal,
                           ma.original_name, b.stored_name, b.sha256, b.mime_type, b.size_bytes
                    FROM message_attachments ma
                    JOIN conversations c ON c.id = ma.conversation_id
                    JOIN attachment_blobs b ON b.sha256 = ma.sha256
                    LEFT JOIN attachment_reference_blobs arb ON arb.sha256 = b.sha256
                    LEFT JOIN attachment_references ar ON ar.id = arb.reference_id
                        AND ar.conversation_id = ma.conversation_id
                        AND ar.message_ordinal = ma.message_ordinal
                    {where}
                    GROUP BY ma.id
                    HAVING COUNT(ar.id) = 0
                    ORDER BY c.id, ma.message_ordinal, ma.original_name COLLATE NOCASE""",
                params,
            ).fetchall()
        return [AttachmentSummary(**dict(row)) for row in rows]

    def list_attachments(
        self, source: str | None = None, external_id: str | None = None
    ) -> list[AttachmentSummary]:
        """List stored attachments, optionally scoped to one conversation."""
        filters: list[str] = []
        params: list[Any] = []
        if source is not None:
            filters.append("c.source = ?")
            params.append(source)
        if external_id is not None:
            filters.append("c.external_id = ?")
            params.append(external_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT c.source, c.external_id AS conversation_id, c.title AS conversation_title,
                       ma.message_ordinal, ma.original_name, b.stored_name, b.sha256,
                       b.mime_type, b.size_bytes
                FROM message_attachments AS ma
                JOIN conversations AS c ON c.id = ma.conversation_id
                JOIN attachment_blobs AS b ON b.sha256 = ma.sha256
                {where}
                ORDER BY c.id, ma.message_ordinal, ma.original_name COLLATE NOCASE
                """,
                params,
            ).fetchall()
        return [AttachmentSummary(**dict(row)) for row in rows]

    def get_attachment_content(self, sha256: str) -> bytes:
        """Retrieve a stored binary by its SHA-256 digest."""
        digest = sha256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Attachment SHA-256 must be a 64-character hexadecimal digest.")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT content FROM attachment_blobs WHERE sha256 = ?", (digest,)
            ).fetchone()
        if row is None:
            raise KeyError(f"Stored attachment not found: {digest}")
        content = bytes(row["content"])
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Stored attachment failed its SHA-256 integrity check.")
        return content

    def export_attachments(
        self,
        output_dir: Path,
        source: str | None = None,
        external_id: str | None = None,
    ) -> list[Path]:
        """Export stored binary attachments using content-hash filenames."""
        output_dir = Path(output_dir).expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        filters: list[str] = []
        params: list[Any] = []
        if source is not None:
            filters.append("c.source = ?")
            params.append(source)
        if external_id is not None:
            filters.append("c.external_id = ?")
            params.append(external_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT DISTINCT b.sha256, b.stored_name, b.content
                FROM attachment_blobs AS b
                JOIN message_attachments AS ma ON ma.sha256 = b.sha256
                JOIN conversations AS c ON c.id = ma.conversation_id
                {where}
                ORDER BY b.sha256
                """,
                params,
            ).fetchall()
        written: list[Path] = []
        for row in rows:
            target = output_dir / row["stored_name"]
            content = row["content"]
            if target.exists():
                existing_hash = hashlib.sha256(target.read_bytes()).hexdigest()
                if existing_hash != row["sha256"]:
                    raise FileExistsError(
                        f"Refusing to overwrite an unrelated file: {target}"
                    )
            else:
                target.write_bytes(content)
            written.append(target)
        return written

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

            semantic_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'semantic_embeddings'"
            ).fetchone()
            if semantic_table is not None:
                semantic_rows = connection.execute(
                    "SELECT message_id, content_hash, vector, dimensions FROM semantic_embeddings"
                ).fetchall()
                for embedding in semantic_rows:
                    digest = embedding["content_hash"]
                    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                        issues.append(
                            f"Invalid semantic embedding content hash: message {embedding['message_id']}"
                        )
                    dimensions = embedding["dimensions"]
                    vector = embedding["vector"]
                    if not isinstance(dimensions, int) or dimensions <= 0 or vector is None or len(vector) != dimensions * 4:
                        issues.append(
                            f"Invalid semantic embedding vector size: message {embedding['message_id']}"
                        )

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

            knowledge_count = connection.execute(
                "SELECT COUNT(*) FROM knowledge_entries"
            ).fetchone()[0]
            indexed_knowledge_count = connection.execute(
                "SELECT COUNT(*) FROM knowledge_search"
            ).fetchone()[0]
            if knowledge_count != indexed_knowledge_count:
                issues.append(
                    f"Knowledge full-text index mismatch: {indexed_knowledge_count} indexed "
                    f"for {knowledge_count} entries"
                )

            blob_rows = connection.execute(
                "SELECT sha256, size_bytes, content FROM attachment_blobs"
            ).fetchall()
            for blob in blob_rows:
                if len(blob["content"]) != blob["size_bytes"]:
                    issues.append(f"Attachment size mismatch: {blob['sha256']}")
                if hashlib.sha256(blob["content"]).hexdigest() != blob["sha256"]:
                    issues.append(f"Attachment hash mismatch: {blob['sha256']}")

            orphaned_blobs = connection.execute(
                """
                SELECT COUNT(*) FROM attachment_blobs AS b
                LEFT JOIN message_attachments AS ma ON ma.sha256 = b.sha256
                WHERE ma.id IS NULL
                """
            ).fetchone()[0]
            if orphaned_blobs:
                issues.append(f"Unreferenced attachment blobs: {orphaned_blobs}")

            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version != _SCHEMA_VERSION:
                issues.append(
                    f"Unexpected database schema version: {version}; "
                    f"expected {_SCHEMA_VERSION}"
                )
        return issues

    def list_conversations(
        self, limit: int = 500, source: str | None = None,
        category: str | None = None, tag: str | None = None, offset: int = 0,
    ) -> list[ConversationSummary]:
        """List a page of recent conversations with optional filters."""
        if not 1 <= limit <= 5000:
            raise ValueError("Conversation limit must be between 1 and 5000.")
        if offset < 0:
            raise ValueError("Conversation offset must be zero or greater.")
        filters: list[str] = []
        params: list[Any] = []
        if source:
            filters.append("c.source = ?")
            params.append(source)
        if category:
            filters.append("c.category = ?")
            params.append(category)
        if tag:
            filters.append("EXISTS (SELECT 1 FROM conversation_tags ct JOIN tags t ON t.id = ct.tag_id WHERE ct.conversation_id = c.id AND t.name = ? COLLATE NOCASE)")
            params.append(tag)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        params.extend((limit, offset))
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT c.id AS database_id, c.external_id, c.source, c.title,
                       c.created_at, c.updated_at, c.category, COUNT(m.id) AS message_count
                FROM conversations AS c
                LEFT JOIN messages AS m ON m.conversation_id = c.id
                {where}
                GROUP BY c.id
                ORDER BY COALESCE(c.updated_at, c.created_at, c.imported_at) DESC, c.id DESC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        return [ConversationSummary(**dict(row)) for row in rows]
    def get_conversation(self, database_id: int) -> tuple[ConversationSummary, list[StoredMessage]] | None:
        """Fetch one conversation and its messages in their original order."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT c.id AS database_id, c.external_id, c.source, c.title,
                       c.created_at, c.updated_at, c.category, COUNT(m.id) AS message_count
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

    def set_category(self, database_id: int, category: str | None) -> None:
        normalized = category.strip() if category else None
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE conversations SET category = ? WHERE id = ?",
                (normalized or None, database_id),
            )
            if cursor.rowcount == 0:
                raise ValueError(f"Conversation {database_id} does not exist.")

    def set_tags(self, database_id: int, tags: Iterable[str]) -> None:
        normalized: list[str] = []
        seen: set[str] = set()
        for value in tags:
            name = value.strip()
            key = name.casefold()
            if name and key not in seen:
                normalized.append(name)
                seen.add(key)
        with self._connection() as connection:
            exists = connection.execute("SELECT 1 FROM conversations WHERE id = ?", (database_id,)).fetchone()
            if exists is None:
                raise ValueError(f"Conversation {database_id} does not exist.")
            connection.execute("DELETE FROM conversation_tags WHERE conversation_id = ?", (database_id,))
            for name in normalized:
                connection.execute("INSERT INTO tags(name) VALUES (?) ON CONFLICT(name) DO NOTHING", (name,))
                tag_id = connection.execute("SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)).fetchone()["id"]
                connection.execute("INSERT INTO conversation_tags(conversation_id, tag_id) VALUES (?, ?)", (database_id, tag_id))

    def get_tags(self, database_id: int) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute("SELECT t.name FROM tags t JOIN conversation_tags ct ON ct.tag_id = t.id WHERE ct.conversation_id = ? ORDER BY t.name COLLATE NOCASE", (database_id,)).fetchall()
        return [row["name"] for row in rows]

    def list_sources(self) -> list[str]:
        """Return distinct import sources currently present in the archive."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT source FROM conversations ORDER BY source COLLATE NOCASE"
            ).fetchall()
        return [row["source"] for row in rows]

    def list_categories(self) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute("SELECT DISTINCT category FROM conversations WHERE category IS NOT NULL AND category != '' ORDER BY category COLLATE NOCASE").fetchall()
        return [row["category"] for row in rows]

    def clear_archive(self) -> None:
        """Permanently remove all imported conversations and archive metadata/files."""
        with self._connection() as connection:
            connection.execute("DELETE FROM message_search")
            connection.execute("DELETE FROM conversations")
            connection.execute("DELETE FROM tags")
            # Schema v5 uses cascading references for linked attachment records.
            connection.execute("DELETE FROM attachment_blobs")

    def list_tags(self) -> list[tuple[str, int]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT t.name, COUNT(ct.conversation_id) AS usage_count FROM tags t LEFT JOIN conversation_tags ct ON ct.tag_id = t.id GROUP BY t.id ORDER BY t.name COLLATE NOCASE").fetchall()
        return [(row["name"], row["usage_count"]) for row in rows]

    @staticmethod
    def _validate_knowledge_fields(
        kind: str, title: str, content: str, status: str, importance: int
    ) -> tuple[str, str, str, str, int]:
        allowed_kinds = {"decision", "task", "project", "note", "idea", "event"}
        allowed_statuses = {"active", "completed", "archived", "superseded"}
        normalized_kind = kind.strip().lower()
        normalized_status = status.strip().lower()
        normalized_title = title.strip()
        normalized_content = content.strip()
        if normalized_kind not in allowed_kinds:
            raise ValueError(f"Unsupported knowledge kind: {kind}")
        if normalized_status not in allowed_statuses:
            raise ValueError(f"Unsupported knowledge status: {status}")
        if not normalized_title:
            raise ValueError("Knowledge entry title must not be empty.")
        if not normalized_content:
            raise ValueError("Knowledge entry content must not be empty.")
        if isinstance(importance, bool) or not 1 <= importance <= 5:
            raise ValueError("Knowledge importance must be between 1 and 5.")
        return normalized_kind, normalized_title, normalized_content, normalized_status, importance

    @staticmethod
    def _insert_knowledge_source(
        connection: sqlite3.Connection,
        entry_id: int,
        source: str,
        external_id: str,
        message_ordinal: int | None,
    ) -> None:
        platform = source.strip().lower()
        conversation_key = external_id.strip()
        if not platform or not conversation_key:
            raise ValueError("Knowledge source platform and conversation ID are required.")
        conversation = connection.execute(
            "SELECT id, title FROM conversations WHERE source = ? AND external_id = ?",
            (platform, conversation_key),
        ).fetchone()
        if conversation is None:
            raise ValueError("The referenced conversation does not exist in this archive.")
        ordinal = -1 if message_ordinal is None else message_ordinal
        if ordinal < -1:
            raise ValueError("Message ordinal must be zero or greater.")
        message_hash = None
        if ordinal >= 0:
            message = connection.execute(
                "SELECT content FROM messages WHERE conversation_id = ? AND ordinal = ?",
                (conversation["id"], ordinal),
            ).fetchone()
            if message is None:
                raise ValueError("The referenced message does not exist in this conversation.")
            message_hash = hashlib.sha256(message["content"].encode("utf-8")).hexdigest()
        connection.execute(
            """INSERT INTO knowledge_sources
               (entry_id, conversation_id, source, external_id, conversation_title,
                message_ordinal, message_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(entry_id, source, external_id, message_ordinal) DO NOTHING""",
            (entry_id, conversation["id"], platform, conversation_key,
             conversation["title"], ordinal, message_hash),
        )

    def create_knowledge_entry(
        self,
        kind: str,
        title: str,
        content: str,
        *,
        status: str = "active",
        importance: int = 3,
        sources: Iterable[tuple[str, str, int | None]] = (),
    ) -> int:
        """Create a curated knowledge item and optionally attach conversation/message provenance."""
        kind, title, content, status, importance = self._validate_knowledge_fields(
            kind, title, content, status, importance
        )
        with self._connection() as connection:
            cursor = connection.execute(
                """INSERT INTO knowledge_entries(kind, title, content, status, importance)
                   VALUES (?, ?, ?, ?, ?)""",
                (kind, title, content, status, importance),
            )
            entry_id = int(cursor.lastrowid)
            connection.execute(
                """INSERT INTO knowledge_search(rowid, title, content, kind, status, entry_id)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (entry_id, title, content, kind, status, str(entry_id)),
            )
            for source, external_id, ordinal in sources:
                self._insert_knowledge_source(
                    connection, entry_id, source, external_id, ordinal
                )
        return entry_id

    def update_knowledge_entry(
        self,
        entry_id: int,
        *,
        kind: str | None = None,
        title: str | None = None,
        content: str | None = None,
        status: str | None = None,
        importance: int | None = None,
    ) -> None:
        """Update a knowledge item while keeping its full-text index synchronized."""
        with self._connection() as connection:
            current = connection.execute(
                "SELECT * FROM knowledge_entries WHERE id = ?", (entry_id,)
            ).fetchone()
            if current is None:
                raise KeyError(f"Knowledge entry not found: {entry_id}")
            values = self._validate_knowledge_fields(
                kind if kind is not None else current["kind"],
                title if title is not None else current["title"],
                content if content is not None else current["content"],
                status if status is not None else current["status"],
                importance if importance is not None else current["importance"],
            )
            normalized_kind, normalized_title, normalized_content, normalized_status, normalized_importance = values
            connection.execute(
                """UPDATE knowledge_entries SET kind = ?, title = ?, content = ?, status = ?,
                   importance = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (normalized_kind, normalized_title, normalized_content, normalized_status,
                 normalized_importance, entry_id),
            )
            connection.execute("DELETE FROM knowledge_search WHERE rowid = ?", (entry_id,))
            connection.execute(
                """INSERT INTO knowledge_search(rowid, title, content, kind, status, entry_id)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (entry_id, normalized_title, normalized_content, normalized_kind,
                 normalized_status, str(entry_id)),
            )

    def delete_knowledge_entry(self, entry_id: int) -> bool:
        """Delete one knowledge item and its provenance links."""
        with self._connection() as connection:
            connection.execute("DELETE FROM knowledge_search WHERE rowid = ?", (entry_id,))
            cursor = connection.execute("DELETE FROM knowledge_entries WHERE id = ?", (entry_id,))
        return cursor.rowcount > 0

    def link_knowledge_source(
        self, entry_id: int, source: str, external_id: str,
        message_ordinal: int | None = None,
    ) -> None:
        """Link an existing knowledge item to an imported conversation or exact message."""
        with self._connection() as connection:
            if connection.execute(
                "SELECT 1 FROM knowledge_entries WHERE id = ?", (entry_id,)
            ).fetchone() is None:
                raise KeyError(f"Knowledge entry not found: {entry_id}")
            self._insert_knowledge_source(
                connection, entry_id, source, external_id, message_ordinal
            )

    def unlink_knowledge_source(self, entry_id: int, source_id: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM knowledge_sources WHERE id = ? AND entry_id = ?",
                (source_id, entry_id),
            )
        return cursor.rowcount > 0

    def list_knowledge_sources(self, entry_id: int) -> list[KnowledgeSourceSummary]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT ks.id AS source_id, ks.source, ks.external_id, ks.conversation_title,
                          ks.message_ordinal, m.role AS message_role,
                          m.content AS message_content, ks.message_hash,
                          ks.conversation_id
                   FROM knowledge_sources ks
                   LEFT JOIN messages m ON m.conversation_id = ks.conversation_id
                       AND m.ordinal = ks.message_ordinal AND ks.message_ordinal >= 0
                   WHERE ks.entry_id = ? ORDER BY ks.id""",
                (entry_id,),
            ).fetchall()
        results: list[KnowledgeSourceSummary] = []
        for row in rows:
            ordinal = row["message_ordinal"]
            if row["conversation_id"] is None:
                source_status = "conversation_missing"
            elif ordinal < 0:
                source_status = "available"
            elif row["message_content"] is None:
                source_status = "message_missing"
            else:
                digest = hashlib.sha256(row["message_content"].encode("utf-8")).hexdigest()
                source_status = "available" if digest == row["message_hash"] else "message_changed"
            results.append(KnowledgeSourceSummary(
                source_id=row["source_id"], source=row["source"], external_id=row["external_id"],
                conversation_title=row["conversation_title"],
                message_ordinal=None if ordinal < 0 else ordinal,
                message_role=row["message_role"],
                message_excerpt=(row["message_content"][:500] if row["message_content"] is not None else None),
                status=source_status,
            ))
        return results

    def list_knowledge_entries(
        self, *, query: str | None = None, kind: str | None = None,
        status: str | None = None, limit: int = 100, offset: int = 0,
    ) -> list[KnowledgeEntrySummary]:
        """List or full-text search curated knowledge items."""
        if not 1 <= limit <= 1000:
            raise ValueError("Knowledge entry limit must be between 1 and 1000.")
        if offset < 0:
            raise ValueError("Knowledge entry offset must be zero or greater.")
        filters: list[str] = []
        params: list[Any] = []
        if query and query.strip():
            filters.append("knowledge_search MATCH ?")
            params.append(query.strip())
        if kind:
            normalized_kind = kind.strip().lower()
            if normalized_kind not in {"decision", "task", "project", "note", "idea", "event"}:
                raise ValueError(f"Unsupported knowledge kind: {kind}")
            filters.append("k.kind = ?")
            params.append(normalized_kind)
        if status:
            normalized_status = status.strip().lower()
            if normalized_status not in {"active", "completed", "archived", "superseded"}:
                raise ValueError(f"Unsupported knowledge status: {status}")
            filters.append("k.status = ?")
            params.append(normalized_status)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        params.extend((limit, offset))
        with self._connection() as connection:
            rows = connection.execute(
                f"""SELECT k.id AS entry_id, k.kind, k.title, k.content, k.status,
                           k.importance, k.created_at, k.updated_at,
                           COUNT(ks.id) AS source_count
                    FROM knowledge_entries k
                    LEFT JOIN knowledge_sources ks ON ks.entry_id = k.id
                    LEFT JOIN knowledge_search ON CAST(knowledge_search.entry_id AS INTEGER) = k.id
                    {where}
                    GROUP BY k.id
                    ORDER BY k.importance DESC, k.updated_at DESC, k.id DESC
                    LIMIT ? OFFSET ?""",
                params,
            ).fetchall()
        return [KnowledgeEntrySummary(**dict(row)) for row in rows]

    def get_knowledge_entry(self, entry_id: int) -> KnowledgeEntrySummary | None:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT k.id AS entry_id, k.kind, k.title, k.content, k.status,
                          k.importance, k.created_at, k.updated_at,
                          COUNT(ks.id) AS source_count
                   FROM knowledge_entries k
                   LEFT JOIN knowledge_sources ks ON ks.entry_id = k.id
                   WHERE k.id = ? GROUP BY k.id""",
                (entry_id,),
            ).fetchone()
        return KnowledgeEntrySummary(**dict(row)) if row is not None else None

    def counts(self) -> tuple[int, int]:
        """Return (conversation_count, message_count)."""
        with self._connection() as connection:
            conversations = connection.execute(
                "SELECT COUNT(*) FROM conversations"
            ).fetchone()[0]
            messages = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        return conversations, messages
