import json
from pathlib import Path

from contextvault.importers.chatgpt import import_chatgpt


def test_chatgpt_import_preserves_named_attachment_references(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "conversation-1",
                    "title": "Files",
                    "mapping": {
                        "message-1": {
                            "message": {
                                "author": {"role": "user"},
                                "content": {
                                    "content_type": "multimodal_text",
                                    "parts": ["Please review this file."],
                                },
                                "attachments": [
                                    {"file_name": "report.pdf"},
                                    {"filename": "diagram.png"},
                                ],
                            }
                        }
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    conversations = import_chatgpt(source)

    assert len(conversations) == 1
    assert conversations[0].messages[0].attachments == ["report.pdf", "diagram.png"]


def test_chatgpt_import_preserves_asset_pointer_only_messages(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "conversation-2",
                    "title": "Image",
                    "mapping": {
                        "message-1": {
                            "message": {
                                "author": {"role": "user"},
                                "content": {
                                    "content_type": "multimodal_text",
                                    "parts": [
                                        {
                                            "content_type": "image_asset_pointer",
                                            "asset_pointer": "file-service://asset-123",
                                        }
                                    ],
                                },
                            }
                        }
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    conversations = import_chatgpt(source)

    assert len(conversations) == 1
    assert conversations[0].messages[0].content == ""
    assert conversations[0].messages[0].attachments == ["file-service://asset-123"]
