from pathlib import Path

from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def test_categories_and_tags_can_be_assigned_and_filtered(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="one", title="Python notes", source="chatgpt",
                messages=[Message(role="user", content="SQLite migration")],
            ),
            Conversation(
                conversation_id="two", title="Travel plan", source="claude",
                messages=[Message(role="assistant", content="Train itinerary")],
            ),
        ]
    )
    summaries = {item.external_id: item for item in store.list_conversations()}
    first, second = summaries["one"], summaries["two"]
    store.set_category(first.database_id, "Development")
    store.set_tags(first.database_id, ["Python", "Research", "python"])
    store.set_category(second.database_id, "Personal")
    store.set_tags(second.database_id, ["Travel"])

    assert store.get_tags(first.database_id) == ["Python", "Research"]
    assert store.list_categories() == ["Development", "Personal"]
    assert store.list_tags() == [("Python", 1), ("Research", 1), ("Travel", 1)]
    assert [item.external_id for item in store.list_conversations(category="Development")] == ["one"]
    assert [item.external_id for item in store.list_conversations(tag="python")] == ["one"]
    assert [item.external_id for item in store.list_conversations(source="claude")] == ["two"]


def test_category_can_be_cleared_and_unknown_ids_are_rejected(tmp_path: Path) -> None:
    store = ArchiveStore(tmp_path / "archive.sqlite3")
    store.import_conversations([Conversation(conversation_id="one", title="One", source="test")])
    summary = store.list_conversations()[0]
    store.set_category(summary.database_id, "Temporary")
    store.set_category(summary.database_id, None)
    assert store.list_categories() == []
    try:
        store.set_tags(999, ["orphan"])
    except ValueError as exc:
        assert "does not exist" in str(exc)
    else:
        raise AssertionError("Expected unknown conversation ID to be rejected")
