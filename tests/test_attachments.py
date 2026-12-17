import hashlib
import sqlite3
from pathlib import Path

import pytest

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def _store_with_conversation(tmp_path: Path) -> ArchiveStore:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="attachment-test",
                title="Attachment test",
                source="chatgpt",
                messages=[
                    Message(role="user", content="Please inspect this file."),
                    Message(role="assistant", content="The file is attached."),
                ],
            )
        ]
    )
    return store


def test_attachment_is_stored_deduplicated_and_exported(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    source_file = tmp_path / "report final.pdf"
    payload = b"%PDF-1.7\nprivate attachment bytes"
    source_file.write_bytes(payload)

    assert store.add_attachment(source_file, "chatgpt", "attachment-test", 0) is True
    assert store.add_attachment(source_file, "chatgpt", "attachment-test", 0) is False

    attachments = store.list_attachments()
    assert len(attachments) == 1
    item = attachments[0]
    assert item.original_name == "report final.pdf"
    assert item.sha256 == hashlib.sha256(payload).hexdigest()
    assert item.size_bytes == len(payload)
    assert item.mime_type == "application/pdf"

    exported = store.export_attachments(tmp_path / "exported")
    assert len(exported) == 1
    assert exported[0].name == item.stored_name
    assert exported[0].read_bytes() == payload
    assert store.verify() == []


def test_attachment_blob_is_deduplicated_across_messages(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("same bytes", encoding="utf-8")
    second.write_text("same bytes", encoding="utf-8")

    assert store.add_attachment(first, "chatgpt", "attachment-test", 0)
    assert store.add_attachment(second, "chatgpt", "attachment-test", 1)

    with sqlite3.connect(store.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM attachment_blobs").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM message_attachments").fetchone()[0] == 2


def test_attachment_rejects_unknown_message_and_oversized_file(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    source_file = tmp_path / "large.bin"
    source_file.write_bytes(b"12345")

    with pytest.raises(ValueError, match="Message ordinal"):
        store.add_attachment(source_file, "chatgpt", "attachment-test", 9)

    with pytest.raises(ValueError, match="size limit"):
        store.add_attachment(
            source_file, "chatgpt", "attachment-test", 0, max_size_bytes=4
        )


def test_attachment_backup_and_restore_preserve_binary_content(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    source_file = tmp_path / "notes.txt"
    source_file.write_bytes(b"backup must include attachment bytes")
    store.add_attachment(source_file, "chatgpt", "attachment-test", 1)

    backup = tmp_path / "archive-backup.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    store.backup_to(backup)
    ArchiveStore.restore_from(backup, restored)

    restored_store = ArchiveStore(restored)
    exported = restored_store.export_attachments(tmp_path / "restored-files")
    assert len(exported) == 1
    assert exported[0].read_bytes() == source_file.read_bytes()
    assert restored_store.verify() == []


def test_attachment_export_refuses_to_overwrite_unrelated_file(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    source_file = tmp_path / "notes.txt"
    source_file.write_bytes(b"original")
    store.add_attachment(source_file, "chatgpt", "attachment-test", 0)

    attachment = store.list_attachments()[0]
    output = tmp_path / "exported"
    output.mkdir()
    (output / attachment.stored_name).write_bytes(b"unrelated")

    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        store.export_attachments(output)


def test_reimport_keeps_attachment_only_when_message_is_unchanged(tmp_path: Path) -> None:
    store = _store_with_conversation(tmp_path)
    source_file = tmp_path / "linked.txt"
    source_file.write_text("linked to first message", encoding="utf-8")
    store.add_attachment(source_file, "chatgpt", "attachment-test", 0)

    unchanged = Conversation(
        conversation_id="attachment-test",
        title="Renamed title",
        source="chatgpt",
        messages=[
            Message(role="user", content="Please inspect this file."),
            Message(role="assistant", content="The file is attached."),
        ],
    )
    store.import_conversations([unchanged])
    assert len(store.list_attachments()) == 1

    changed = Conversation(
        conversation_id="attachment-test",
        title="Changed message",
        source="chatgpt",
        messages=[
            Message(role="user", content="This is now a different message."),
            Message(role="assistant", content="The file is attached."),
        ],
    )
    store.import_conversations([changed])
    assert store.list_attachments() == []
    with sqlite3.connect(store.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM attachment_blobs").fetchone()[0] == 0
