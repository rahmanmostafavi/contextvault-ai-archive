import json
from pathlib import Path

from contextvault.exporters.html import conversation_to_html, export_html
from contextvault.exporters.json_archive import export_json
from contextvault.models import Conversation, Message


def sample() -> Conversation:
    return Conversation(
        conversation_id="c-1",
        title="گفت‌وگوی نمونه",
        source="chatgpt",
        messages=[
            Message(
                role="assistant",
                content='Hello <script>alert("x")</script>\nسلام',
                attachments=["report <final>.pdf"],
                metadata={"model": "example"},
            )
        ],
        metadata={"category": "نمونه"},
    )


def test_json_export_preserves_normalized_fields(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "archive.json"
    assert export_json([sample()], target) == target
    payload = json.loads(target.read_text(encoding="utf-8"))

    assert payload["format"] == "contextvault"
    assert payload["format_version"] == 1
    conversation = payload["conversations"][0]
    assert conversation["title"] == "گفت‌وگوی نمونه"
    assert conversation["metadata"]["category"] == "نمونه"
    assert conversation["messages"][0]["attachments"] == ["report <final>.pdf"]


def test_html_export_escapes_untrusted_content(tmp_path: Path) -> None:
    rendered = conversation_to_html(sample())
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "report &lt;final&gt;.pdf" in rendered

    files = export_html([sample()], tmp_path / "html")
    assert len(files) == 1
    assert files[0].suffix == ".html"
    assert files[0].exists()
