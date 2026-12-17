import json
from pathlib import Path

from contextvault.importers.chatgpt import import_chatgpt
from contextvault.importers.claude import import_claude


def test_import_claude_export(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "claude-1",
                    "name": "Claude sample",
                    "chat_messages": [
                        {"uuid": "m1", "sender": "human", "text": "Question"},
                        {"uuid": "m2", "sender": "assistant", "text": "Answer"},
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    result = import_claude(source)
    assert len(result) == 1
    assert result[0].source == "claude"
    assert [message.content for message in result[0].messages] == ["Question", "Answer"]


def test_import_chatgpt_mapping_export(tmp_path: Path) -> None:
    source = tmp_path / "conversations.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "chatgpt-1",
                    "title": "ChatGPT sample",
                    "mapping": {
                        "assistant-node": {
                            "message": {
                                "author": {"role": "assistant"},
                                "create_time": 2,
                                "content": {"content_type": "text", "parts": ["Answer"]},
                            }
                        },
                        "user-node": {
                            "message": {
                                "author": {"role": "user"},
                                "create_time": 1,
                                "content": {"content_type": "text", "parts": ["Question"]},
                            }
                        },
                        "empty-node": {"message": None},
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    result = import_chatgpt(source)
    assert len(result) == 1
    assert result[0].source == "chatgpt"
    assert [message.content for message in result[0].messages] == ["Question", "Answer"]
    assert result[0].messages[0].created_at == "1970-01-01T00:00:01+00:00"
