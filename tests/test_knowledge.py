from pathlib import Path

import pytest

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def _conversation() -> Conversation:
    return Conversation(
        conversation_id="source-conversation-1",
        title="Project planning",
        source="chatgpt",
        messages=[
            Message(role="user", content="We should ship the first release in March."),
            Message(role="assistant", content="Decision: use SQLite and keep all data local."),
        ],
    )


def test_knowledge_entry_crud_search_and_provenance(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations([_conversation()])

    entry_id = store.create_knowledge_entry(
        "decision",
        "Use SQLite for local storage",
        "The first release will use SQLite and keep user data on the local machine.",
        importance=5,
        sources=[("chatgpt", "source-conversation-1", 1)],
    )

    entry = store.get_knowledge_entry(entry_id)
    assert entry is not None
    assert entry.kind == "decision"
    assert entry.status == "active"
    assert entry.importance == 5
    assert entry.source_count == 1
    assert store.list_knowledge_entries(query="SQLite", kind="decision")[0].entry_id == entry_id

    sources = store.list_knowledge_sources(entry_id)
    assert len(sources) == 1
    assert sources[0].conversation_title == "Project planning"
    assert sources[0].message_ordinal == 1
    assert sources[0].message_role == "assistant"
    assert sources[0].status == "available"

    store.update_knowledge_entry(
        entry_id, content="SQLite remains the selected local database.", status="completed"
    )
    updated = store.get_knowledge_entry(entry_id)
    assert updated is not None
    assert updated.status == "completed"
    assert store.list_knowledge_entries(query="first release") == []
    assert store.list_knowledge_entries(query="selected local database")[0].entry_id == entry_id

    assert store.delete_knowledge_entry(entry_id)
    assert store.get_knowledge_entry(entry_id) is None
    assert store.list_knowledge_sources(entry_id) == []
    assert store.verify() == []


def test_knowledge_source_detects_changed_and_deleted_conversation(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    conversation = _conversation()
    store.import_conversations([conversation])
    entry_id = store.create_knowledge_entry(
        "note", "Release timing", "The release is planned for March.",
        sources=[("chatgpt", "source-conversation-1", 0)],
    )

    conversation.messages[0].content = "The release is now planned for April."
    store.import_conversations([conversation])
    assert store.list_knowledge_sources(entry_id)[0].status == "message_changed"

    store.clear_archive()
    source = store.list_knowledge_sources(entry_id)[0]
    assert source.status == "conversation_missing"
    assert source.conversation_title == "Project planning"
    assert store.get_knowledge_entry(entry_id) is not None
    assert store.verify() == []


def test_knowledge_creation_rolls_back_when_source_is_invalid(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    with pytest.raises(ValueError, match="does not exist"):
        store.create_knowledge_entry(
            "idea", "An idea", "Keep a local-first design.",
            sources=[("chatgpt", "missing-conversation", None)],
        )
    assert store.list_knowledge_entries() == []


@pytest.mark.parametrize(
    ("kind", "status", "importance"),
    [
        ("unknown", "active", 3),
        ("note", "unknown", 3),
        ("note", "active", 0),
    ],
)
def test_knowledge_fields_are_validated(
    tmp_path: Path, kind: str, status: str, importance: int
) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    with pytest.raises(ValueError):
        store.create_knowledge_entry(
            kind, "Title", "Content", status=status, importance=importance
        )


def test_knowledge_entries_survive_backup_and_restore(tmp_path: Path) -> None:
    database = tmp_path / "archive.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    store = ArchiveStore(database)
    store.create_knowledge_entry("project", "ContextVault", "Build a personal knowledge base.")
    store.backup_to(backup)

    ArchiveStore.restore_from(backup, restored)
    restored_store = ArchiveStore(restored)

    entries = restored_store.list_knowledge_entries(query="personal knowledge")
    assert len(entries) == 1
    assert entries[0].title == "ContextVault"
    assert restored_store.verify() == []
