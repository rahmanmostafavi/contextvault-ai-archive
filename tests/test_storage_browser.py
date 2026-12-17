from pathlib import Path

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def test_archive_browser_lists_and_retrieves_conversations(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="claude-001",
                title="Research notes",
                source="claude",
                created_at="2026-01-01T10:00:00Z",
                messages=[
                    Message(
                        role="user",
                        content="Find reliable sources",
                        attachments=["notes.pdf"],
                    ),
                    Message(role="assistant", content="Here is a summary."),
                ],
            ),
            Conversation(
                conversation_id="gpt-002",
                title="Code review",
                source="chatgpt",
                messages=[Message(role="assistant", content="Review complete.")],
            ),
        ]
    )

    summaries = store.list_conversations()
    assert len(summaries) == 2
    assert {item.external_id for item in summaries} == {"claude-001", "gpt-002"}
    assert next(item for item in summaries if item.external_id == "claude-001").message_count == 2

    found = store.get_conversation_by_external_id("claude", "claude-001")
    assert found is not None
    summary, messages = found
    assert summary.title == "Research notes"
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[0].attachments == ["notes.pdf"]
    assert messages[1].content == "Here is a summary."


def test_archive_browser_returns_none_for_unknown_conversation(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    assert store.get_conversation_by_external_id("chatgpt", "missing") is None


def test_archive_browser_supports_offset_pagination(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "paged.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id=f"page-{index}",
                title=f"Conversation {index}",
                source="chatgpt",
                messages=[Message(role="user", content=f"Message {index}")],
            )
            for index in range(7)
        ]
    )

    first_page = store.list_conversations(limit=3, offset=0)
    second_page = store.list_conversations(limit=3, offset=3)
    last_page = store.list_conversations(limit=3, offset=6)

    assert len(first_page) == 3
    assert len(second_page) == 3
    assert len(last_page) == 1
    assert {
        item.external_id for item in first_page + second_page + last_page
    } == {f"page-{index}" for index in range(7)}
