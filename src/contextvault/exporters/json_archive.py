"""Portable normalized JSON archive exporter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contextvault.models import Conversation


def conversation_to_dict(conversation: Conversation) -> dict[str, Any]:
    """Serialize a conversation without losing normalized metadata."""
    return {
        "conversation_id": conversation.conversation_id,
        "title": conversation.title,
        "source": conversation.source,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "metadata": conversation.metadata,
        "messages": [
            {
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at,
                "attachments": message.attachments,
                "metadata": message.metadata,
            }
            for message in conversation.messages
        ],
    }


def export_json(conversations: list[Conversation], output_file: Path) -> Path:
    """Write all conversations to one versioned UTF-8 JSON archive."""
    output_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": "contextvault",
        "format_version": 1,
        "conversations": [conversation_to_dict(item) for item in conversations],
    }
    output_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_file
