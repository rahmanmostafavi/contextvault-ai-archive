import sqlite3
from pathlib import Path

import pytest

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def sample_conversation() -> Conversation:
    return Conversation(
        conversation_id="conv-1",
        title="SQLite testing",
        source="chatgpt",
        messages=[
            Message(role="user", content="How does full text search work?"),
            Message(role="assistant", content="SQLite FTS5 indexes searchable text."),
        ],
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-02T00:00:00+00:00",
        metadata={"export": "test"},
    )


def test_import_counts_and_search(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    assert store.import_conversations([sample_conversation()]) == 1
    assert store.counts() == (1, 2)

    results = store.search("FTS5")
    assert len(results) == 1
    assert results[0].conversation_id == "conv-1"
    assert results[0].role == "assistant"
    assert "indexes searchable text" in results[0].content


def test_reimport_replaces_messages_without_duplicates(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    conversation = sample_conversation()
    store.import_conversations([conversation])
    conversation.messages = [Message(role="assistant", content="Updated archive content.")]
    store.import_conversations([conversation])

    assert store.counts() == (1, 1)
    assert store.search("FTS5") == []
    assert store.search("Updated")[0].content == "Updated archive content."


def test_search_rejects_invalid_limit(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    with pytest.raises(ValueError, match="between 1 and 500"):
        store.search("test", limit=0)


def test_failed_import_rolls_back_transaction(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    valid = sample_conversation()
    invalid = Conversation(
        conversation_id="bad",
        title="Bad",
        source="claude",
        messages=[Message(role="assistant", content="x" * 100)],
    )
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "CREATE TRIGGER reject_bad_message BEFORE INSERT ON messages "
            "WHEN NEW.content = 'x' BEGIN SELECT RAISE(ABORT, 'rejected'); END"
        )

    with pytest.raises(sqlite3.IntegrityError):
        store.import_conversations([valid, invalid])
    assert store.counts() == (0, 0)
