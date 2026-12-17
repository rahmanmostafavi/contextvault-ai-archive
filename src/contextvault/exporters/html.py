"""Standalone, self-contained HTML conversation exporter."""

from __future__ import annotations

import html
import re
from pathlib import Path

from contextvault.models import Conversation


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", value).strip(" .")
    return cleaned[:120] or "conversation"


def conversation_to_html(conversation: Conversation) -> str:
    """Render a conversation as safe standalone HTML with escaped user content."""
    title = html.escape(conversation.title)
    source = html.escape(conversation.source)
    conversation_id = html.escape(conversation.conversation_id)
    created = (
        f'<p class="meta">Created: {html.escape(conversation.created_at)}</p>'
        if conversation.created_at
        else ""
    )
    messages: list[str] = []
    for message in conversation.messages:
        role = html.escape(message.role)
        timestamp = (
            f'<time>{html.escape(message.created_at)}</time>'
            if message.created_at
            else ""
        )
        body = html.escape(message.content)
        attachments = ""
        if message.attachments:
            items = "".join(
                f"<li>{html.escape(str(name))}</li>" for name in message.attachments
            )
            attachments = f'<ul class="attachments">{items}</ul>'
        messages.append(
            f'<article class="message"><header><strong>{role}</strong>{timestamp}'
            f"</header><div class=\"content\">{body}</div>{attachments}</article>"
        )
    message_markup = "\n".join(messages) or '<p class="empty">No messages.</p>'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
body {{ max-width: 900px; margin: 0 auto; padding: 2rem 1rem; line-height: 1.6; }}
h1 {{ line-height: 1.2; }}
.meta, .message time {{ color: #777; font-size: .9rem; }}
.message {{ border: 1px solid #8885; border-radius: 12px; padding: 1rem; margin: 1rem 0; }}
.message header {{ display: flex; justify-content: space-between; gap: 1rem; margin-bottom: .75rem; }}
.content {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
.attachments {{ font-size: .9rem; }}
</style>
</head>
<body>
<header><h1>{title}</h1><p class="meta">Source: {source} · ID: {conversation_id}</p>{created}</header>
<main>{message_markup}</main>
</body>
</html>
"""


def export_html(conversations: list[Conversation], output_dir: Path) -> list[Path]:
    """Write one self-contained HTML file per conversation."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, conversation in enumerate(conversations, start=1):
        target = output_dir / f"{index:04d}-{_safe_filename(conversation.title)}.html"
        target.write_text(conversation_to_html(conversation), encoding="utf-8")
        written.append(target)
    return written
