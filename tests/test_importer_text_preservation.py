from pathlib import Path
import json


UNSUPPORTED_PLACEHOLDER = "This block is not supported on your current device yet."


def test_claude_import_preserves_mixed_rtl_ltr_text_and_removes_placeholder(
    tmp_path: Path,
) -> None:
    from contextvault.importers.claude import import_claude

    mixed_text = "سلام، please check API v2 before اجرا؛ نتیجه: موفق."
    source = tmp_path / "claude.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "claude-rtl-1",
                    "chat_messages": [
                        {
                            "sender": "human",
                            "text": f"{mixed_text}\\n{UNSUPPORTED_PLACEHOLDER}\\nخط پایانی",
                        }
                    ],
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    conversations = import_claude(source)

    assert len(conversations) == 1
    assert conversations[0].messages[0].content == f"{mixed_text}\\nخط پایانی"


def test_chatgpt_import_preserves_mixed_rtl_ltr_text_and_removes_placeholder(
    tmp_path: Path,
) -> None:
    from contextvault.importers.chatgpt import import_chatgpt

    mixed_text = "وضعیت CI: all checks passed؛ نسخه v1.2 آماده است."
    source = tmp_path / "chatgpt.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "chatgpt-rtl-1",
                    "mapping": {
                        "message-node": {
                            "message": {
                                "author": {"role": "assistant"},
                                "create_time": 1,
                                "content": {
                                    "content_type": "text",
                                    "parts": [
                                        f"{mixed_text}\\n{UNSUPPORTED_PLACEHOLDER}\\nپایان پیام"
                                    ],
                                },
                            }
                        }
                    },
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    conversations = import_chatgpt(source)

    assert len(conversations) == 1
    assert conversations[0].messages[0].content == f"{mixed_text}\\nپایان پیام"


def test_placeholder_phrase_inside_a_sentence_is_not_removed(tmp_path: Path) -> None:
    from contextvault.importers.claude import import_claude

    source = tmp_path / "claude.json"
    sentence = f"Quoted export text: {UNSUPPORTED_PLACEHOLDER}"
    source.write_text(
        json.dumps(
            [{"uuid": "claude-rtl-2", "chat_messages": [{"sender": "human", "text": sentence}]}]
        ),
        encoding="utf-8",
    )

    conversations = import_claude(source)

    assert conversations[0].messages[0].content == sentence
