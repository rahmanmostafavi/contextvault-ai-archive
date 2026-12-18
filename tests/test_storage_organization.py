import sqlite3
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

def test_version_one_database_is_migrated_without_losing_conversations(tmp_path: Path) -> None:
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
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
                conversation_id INTEGER NOT NULL,
                ordinal INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT,
                attachments_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            INSERT INTO conversations(source, external_id, title)
            VALUES ('claude', 'legacy-1', 'Legacy conversation');
            PRAGMA user_version = 1;
            """
        )

    store = ArchiveStore(database)
    summaries = store.list_conversations()
    assert len(summaries) == 1
    assert summaries[0].external_id == "legacy-1"
    assert summaries[0].category is None
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
        columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
        assert "content_hash" in columns


def test_version_two_database_is_migrated_to_attachment_schema(tmp_path: Path) -> None:
    database = tmp_path / "version-two.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE conversations (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL,
                title TEXT NOT NULL, category TEXT, created_at TEXT, updated_at TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source, external_id)
            );
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL,
                ordinal INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
                created_at TEXT, attachments_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE);
            CREATE TABLE conversation_tags (
                conversation_id INTEGER NOT NULL, tag_id INTEGER NOT NULL,
                PRIMARY KEY(conversation_id, tag_id)
            );
            INSERT INTO conversations(source, external_id, title)
            VALUES ('chatgpt', 'existing', 'Existing record');
            PRAGMA user_version = 2;
            """
        )
    store = ArchiveStore(database)
    assert store.list_conversations()[0].title == "Existing record"
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6


def test_version_five_database_is_migrated_to_knowledge_schema(tmp_path: Path) -> None:
    database = tmp_path / "version-five.sqlite3"
    store = ArchiveStore(database)
    store.import_conversations([
        Conversation(
            conversation_id="preserved", title="Existing archive", source="chatgpt",
            messages=[Message(role="user", content="Existing conversation data")],
        )
    ])
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE knowledge_search")
        connection.execute("DROP TABLE knowledge_sources")
        connection.execute("DROP TABLE knowledge_entries")
        connection.execute("PRAGMA user_version = 5")

    migrated = ArchiveStore(database)

    assert migrated.counts() == (1, 1)
    assert migrated.list_conversations()[0].title == "Existing archive"
    assert migrated.list_knowledge_entries() == []
    assert migrated.verify() == []
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6


def test_version_three_database_is_migrated_to_attachment_schema(tmp_path: Path) -> None:
    database = tmp_path / "version-three.sqlite3"
    ArchiveStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE knowledge_search")
        connection.execute("DROP TABLE knowledge_sources")
        connection.execute("DROP TABLE knowledge_entries")
        connection.execute("DROP TABLE attachment_reference_blobs")
        connection.execute("DROP TABLE attachment_references")
        connection.execute("DROP TABLE attachment_blobs")
        connection.execute("DROP TABLE message_attachments")
        connection.execute("PRAGMA user_version = 3")

    migrated = ArchiveStore(database)
    assert migrated.counts() == (0, 0)
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {"attachment_blobs", "message_attachments", "attachment_references", "attachment_reference_blobs"}.issubset(tables)
