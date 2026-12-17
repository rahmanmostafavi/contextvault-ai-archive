import sqlite3
from pathlib import Path

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def test_verify_reports_healthy_archive(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="healthy",
                title="Healthy",
                source="claude",
                messages=[Message(role="assistant", content="Indexed content")],
            )
        ]
    )
    assert store.verify() == []


def test_verify_detects_missing_fts_entry(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="damaged",
                title="Damaged",
                source="chatgpt",
                messages=[Message(role="assistant", content="Searchable text")],
            )
        ]
    )
    with sqlite3.connect(store.path) as connection:
        connection.execute("DELETE FROM message_search")

    issues = store.verify()
    assert any("missing from full-text index: 1" in issue for issue in issues)


def test_verify_detects_corrupt_semantic_embedding(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="semantic-cache",
                title="Semantic cache",
                source="claude",
                messages=[Message(role="assistant", content="Cached semantic content")],
            )
        ]
    )
    with sqlite3.connect(store.path) as connection:
        message_id = connection.execute("SELECT id FROM messages").fetchone()[0]
        connection.execute(
            """CREATE TABLE semantic_embeddings (
                message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                content_hash TEXT NOT NULL,
                vector BLOB NOT NULL,
                dimensions INTEGER NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO semantic_embeddings VALUES (?, ?, ?, ?)",
            (message_id, "not-a-sha256", b"\\x00\\x00\\x00\\x00", 3),
        )

    issues = store.verify()
    assert any("Invalid semantic embedding content hash" in issue for issue in issues)
    assert any("Invalid semantic embedding vector size" in issue for issue in issues)
