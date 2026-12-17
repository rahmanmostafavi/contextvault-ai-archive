from pathlib import Path

from contextvault.exporters.json_archive import export_json
from contextvault.importers import import_archive
from contextvault.models import Conversation, Message


def test_contextvault_json_export_round_trips_without_losing_metadata(tmp_path: Path) -> None:
    original = Conversation(
        conversation_id="native-1",
        title="Round-trip",
        source="claude",
        created_at="2026-02-01T10:00:00Z",
        updated_at="2026-02-02T10:00:00Z",
        metadata={"workspace": "research"},
        messages=[
            Message(
                role="assistant",
                content="Preserve all normalized fields.",
                created_at="2026-02-01T10:01:00Z",
                attachments=["diagram.png"],
                metadata={"model": "claude-example", "turn": 4},
            )
        ],
    )
    archive = tmp_path / "contextvault.json"
    export_json([original], archive)

    restored = import_archive(archive)
    assert len(restored) == 1
    assert restored[0].conversation_id == original.conversation_id
    assert restored[0].source == original.source
    assert restored[0].metadata == original.metadata
    assert restored[0].messages[0].content == original.messages[0].content
    assert restored[0].messages[0].attachments == ["diagram.png"]
    assert restored[0].messages[0].metadata == {"model": "claude-example", "turn": 4}
