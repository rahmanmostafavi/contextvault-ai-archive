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
    result = store.import_conversations([sample_conversation()])
    assert (result.added, result.updated, result.unchanged) == (1, 0, 0)
    assert store.counts() == (1, 2)

    results = store.search("FTS5")
    assert len(results) == 1
    assert results[0].conversation_id == "conv-1"
    assert results[0].role == "assistant"
    assert "indexes searchable text" in results[0].content


def test_reimport_replaces_messages_without_duplicates(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    conversation = sample_conversation()
    first = store.import_conversations([conversation])
    repeated = store.import_conversations([conversation])
    assert (first.added, repeated.unchanged) == (1, 1)
    conversation.messages = [Message(role="assistant", content="Updated archive content.")]
    changed = store.import_conversations([conversation])
    assert (changed.updated, changed.unchanged) == (1, 0)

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
        messages=[Message(role="assistant", content="x")],
    )
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "CREATE TRIGGER reject_bad_message BEFORE INSERT ON messages "
            "WHEN NEW.content = 'x' BEGIN SELECT RAISE(ABORT, 'rejected'); END"
        )

    with pytest.raises(sqlite3.IntegrityError):
        store.import_conversations([valid, invalid])
    assert store.counts() == (0, 0)


def test_import_summary_counts_mixed_batch_and_preserves_user_organization(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    original = sample_conversation()
    store.import_conversations([original])
    summary = store.list_conversations()[0]
    store.set_category(summary.database_id, "Research")
    store.set_tags(summary.database_id, ["Important"])

    unchanged = sample_conversation()
    changed = sample_conversation()
    changed.title = "Updated title"
    added = Conversation(
        conversation_id="new-conversation",
        title="New conversation",
        source="claude",
        messages=[Message(role="user", content="New material")],
    )
    result = store.import_conversations([unchanged, changed, added])

    assert (result.added, result.updated, result.unchanged) == (1, 1, 1)
    stored = store.get_conversation_by_external_id("chatgpt", "conv-1")
    assert stored is not None
    assert stored[0].title == "Updated title"
    assert store.get_tags(summary.database_id) == ["Important"]
    assert store.get_conversation(summary.database_id)[0].category == "Research"



def test_backup_and_restore_preserve_archive_and_organization(tmp_path: Path) -> None:
    database = tmp_path / "archive.sqlite3"
    backup = tmp_path / "archive-backup.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    store = ArchiveStore(database)
    store.import_conversations([sample_conversation()])
    summary = store.list_conversations()[0]
    store.set_category(summary.database_id, "Research")
    store.set_tags(summary.database_id, ["Important"])

    assert store.backup_to(backup) == backup
    assert ArchiveStore.restore_from(backup, restored) == restored

    restored_store = ArchiveStore(restored)
    assert restored_store.counts() == (1, 2)
    assert restored_store.search("FTS5")[0].conversation_id == "conv-1"
    restored_summary = restored_store.list_conversations()[0]
    assert restored_summary.category == "Research"
    assert restored_store.get_tags(restored_summary.database_id) == ["Important"]
    assert restored_store.verify() == []


def test_backup_refuses_overwrite_without_force(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    destination = tmp_path / "backup.sqlite3"
    store.backup_to(destination)
    with pytest.raises(FileExistsError):
        store.backup_to(destination)


def test_restore_rejects_non_contextvault_database(tmp_path: Path) -> None:
    invalid = tmp_path / "not-an-archive.sqlite3"
    with sqlite3.connect(invalid) as connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
    with pytest.raises(ValueError, match="schema version"):
        ArchiveStore.restore_from(invalid, tmp_path / "restored.sqlite3")



def test_attachment_reference_status_and_explicit_linking(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    conversation = sample_conversation()
    conversation.messages[0].attachments = ["report.pdf", "file_uuid:synthetic-file-id"]
    store.import_conversations([conversation])

    references = store.list_attachment_references("chatgpt", "conv-1")
    assert len(references) == 2
    assert all(item.status == "referenced_missing" for item in references)

    file_path = tmp_path / "report.pdf"
    file_path.write_bytes(b"synthetic report file")
    store.link_attachment_to_reference(
        file_path, "chatgpt", "conv-1", 0, "report.pdf"
    )

    updated = store.list_attachment_references("chatgpt", "conv-1")
    report = next(item for item in updated if item.reference_value == "report.pdf")
    missing = next(item for item in updated if item.reference_value.startswith("file_uuid:"))
    assert report.status == "stored_linked"
    assert report.linked_files == 1
    assert missing.status == "referenced_missing"


def test_get_attachment_content_returns_verified_binary(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations([sample_conversation()])
    file_path = tmp_path / "sample.bin"
    expected = b"synthetic binary attachment payload"
    file_path.write_bytes(expected)
    store.add_attachment(file_path, "chatgpt", "conv-1", 0)

    attachment = store.list_attachments("chatgpt", "conv-1")[0]

    assert store.get_attachment_content(attachment.sha256) == expected


def test_get_attachment_content_rejects_invalid_or_missing_digest(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    with pytest.raises(ValueError, match="64-character hexadecimal"):
        store.get_attachment_content("not-a-digest")
    with pytest.raises(KeyError, match="not found"):
        store.get_attachment_content("0" * 64)


def test_unmatched_binary_attachment_is_reported(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations([sample_conversation()])
    file_path = tmp_path / "unlisted.bin"
    file_path.write_bytes(b"synthetic unmatched content")
    store.add_attachment(file_path, "chatgpt", "conv-1", 0)

    unmatched = store.list_unmatched_attachments("chatgpt", "conv-1")

    assert len(unmatched) == 1
    assert unmatched[0].original_name == "unlisted.bin"

def test_clear_archive_removes_conversations_tags_and_attachment_blobs(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    conversation = sample_conversation()
    conversation.messages[0].attachments = ["report.pdf"]
    store.import_conversations([conversation])
    summary = store.list_conversations()[0]
    store.set_category(summary.database_id, "Work")
    store.set_tags(summary.database_id, ["Important"])
    attachment = tmp_path / "report.pdf"
    attachment.write_bytes(b"synthetic attachment")
    store.add_attachment(attachment, "chatgpt", "conv-1", 0)
    store.clear_archive()
    assert store.counts() == (0, 0)
    assert store.list_sources() == []
    assert store.list_categories() == []
    assert store.list_tags() == []
    assert store.list_attachments() == []
    assert store.search("FTS5") == []
    assert store.verify() == []
