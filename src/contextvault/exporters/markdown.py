import re
from pathlib import Path

from contextvault.models import Conversation


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", value).strip(" .")
    return cleaned[:120] or "conversation"


def conversation_to_markdown(conversation: Conversation) -> str:
    lines = [
        f"# {conversation.title}",
        "",
        f"- Source: {conversation.source}",
        f"- Conversation ID: {conversation.conversation_id}",
    ]
    if conversation.created_at:
        lines.append(f"- Created: {conversation.created_at}")
    lines.extend(["", "---", ""])
    for message in conversation.messages:
        lines.extend([f"## {message.role}", ""])
        if message.created_at:
            lines.extend([f"*{message.created_at}*", ""])
        lines.extend([message.content.rstrip(), "", "---", ""])
    return "\n".join(lines).rstrip() + "\n"


def export_markdown(conversations: list[Conversation], output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, conversation in enumerate(conversations, start=1):
        filename = f"{index:04d}-{_safe_filename(conversation.title)}.md"
        target = output_dir / filename
        target.write_text(conversation_to_markdown(conversation), encoding="utf-8")
        written.append(target)
    return written
