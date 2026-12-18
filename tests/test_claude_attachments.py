import json
from pathlib import Path

from contextvault.importers.claude import import_claude


def test_import_claude_file_references_and_attachment_only_messages(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "conversation-1",
                    "name": "Attachment sample",
                    "chat_messages": [
                        {
                            "uuid": "message-1",
                            "sender": "human",
                            "text": "",
                            "content": [],
                            "files": [
                                {
                                    "file_uuid": "file-123",
                                    "file_name": "report.pdf",
                                }
                            ],
                        },
                        {
                            "uuid": "message-2",
                            "sender": "human",
                            "text": "Please review this",
                            "files": [
                                {
                                    "file_uuid": "file-456",
                                    "file_name": "diagram.png",
                                }
                            ],
                            "attachments": [
                                {
                                    "file_name": "",
                                    "file_size": 128,
                                    "file_type": "text/plain",
                                    "extracted_content": "Extracted text",
                                }
                            ],
                        },
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )

    result = import_claude(source)

    assert len(result) == 1
    assert len(result[0].messages) == 2

    attachment_only = result[0].messages[0]
    assert attachment_only.content == ""
    assert attachment_only.attachments == ["report.pdf", "file_uuid:file-123"]
    assert attachment_only.metadata["files"][0]["file_uuid"] == "file-123"

    message_with_content = result[0].messages[1]
    assert message_with_content.attachments == [
        "diagram.png",
        "file_uuid:file-456",
    ]
    assert message_with_content.metadata["attachments"][0]["extracted_content"] == "Extracted text"


def test_import_claude_deduplicates_attachment_references(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "conversation-2",
                    "chat_messages": [
                        {
                            "sender": "human",
                            "text": "File",
                            "attachments": [{"file_name": "notes.txt"}],
                            "files": [{"file_uuid": "uuid-1", "file_name": "notes.txt"}],
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )

    result = import_claude(source)

    assert result[0].messages[0].attachments == [
        "notes.txt",
        "file_uuid:uuid-1",
    ]

def test_claude_import_removes_unsupported_device_placeholder(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps([{"uuid":"synthetic-placeholder-test","name":"Placeholder filtering","chat_messages":[{"sender":"assistant","text":"متن فارسی\nThis block is not supported on your current device yet.\nEnglish text retained"}]}]),encoding="utf-8")
    result = import_claude(source)
    assert len(result) == 1
    assert "متن فارسی" in result[0].messages[0].content
    assert "English text retained" in result[0].messages[0].content
    assert "This block is not supported" not in result[0].messages[0].content


def test_claude_import_removes_inline_unsupported_device_placeholder(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "inline-placeholder",
                    "chat_messages": [
                        {
                            "sender": "assistant",
                            "text": "Before placeholder: This block is not supported on your current device yet. After placeholder."
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )

    result = import_claude(source)

    assert result[0].messages[0].content == "Before placeholder:  After placeholder."
