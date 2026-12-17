import json
from pathlib import Path

from contextvault.exporters.markdown import conversation_to_markdown
from contextvault.importers.generic_json import import_json


def test_import_simple_json(tmp_path: Path) -> None:
    source = tmp_path / "sample.json"
    source.write_text(
        json.dumps(
            {
                "conversations": [
                    {
                        "id": "abc",
                        "title": "Sample chat",
                        "messages": [
                            {"role": "user", "content": "Hello"},
                            {"role": "assistant", "content": "Hi there"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    conversations = import_json(source)
    assert len(conversations) == 1
    assert conversations[0].title == "Sample chat"
    assert len(conversations[0].messages) == 2
    markdown = conversation_to_markdown(conversations[0])
    assert "# Sample chat" in markdown
    assert "Hello" in markdown
    assert "Hi there" in markdown


def test_empty_json_returns_empty_list(tmp_path: Path) -> None:
    source = tmp_path / "empty.json"
    source.write_text("[]", encoding="utf-8")
    assert import_json(source) == []
