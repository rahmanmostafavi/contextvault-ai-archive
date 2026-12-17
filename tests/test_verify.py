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
