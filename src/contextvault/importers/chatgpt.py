"""Importer for ChatGPT conversations.json exports."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json

from contextvault.models import Conversation, Message


def _timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return str(value)
    return str(value)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = [_content_text(part) for part in content]
        return "\n".join(chunk for chunk in chunks if chunk.strip())
    if not isinstance(content, dict):
        return ""
    if isinstance(content.get("text"), str):
        return content["text"]
    parts = content.get("parts")
    if isinstance(parts, list):
        return _content_text(parts)
    for key in ("result", "content"):
        if key in content:
            extracted = _content_text(content[key])
            if extracted:
                return extracted
    return ""


def _ordered_nodes(mapping: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    nodes = [(key, value) for key, value in mapping.items() if isinstance(value, dict)]
    def sort_key(pair: tuple[str, dict[str, Any]]) -> tuple[float, int]:
        message = pair[1].get("message")
        created = message.get("create_time") if isinstance(message, dict) else None
        try:
            return (float(created), 0) if created is not None else (float("inf"), 1)
        except (TypeError, ValueError):
            return (float("inf"), 1)
    return sorted(enumerate(nodes), key=lambda pair: (sort_key(pair[1]), pair[0])) and [
        pair[1] for pair in sorted(enumerate(nodes), key=lambda pair: (sort_key(pair[1]), pair[0]))
    ]


def import_chatgpt(path: Path) -> list[Conversation]:
    """Load ChatGPT's conversations.json export, including its message-node mapping."""
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    items = data if isinstance(data, list) else data.get("conversations", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        raise ValueError("ChatGPT export must contain a list of conversations.")

    conversations: list[Conversation] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("mapping"), dict):
            continue
        messages: list[Message] = []
        for node_id, node in _ordered_nodes(item["mapping"]):
            raw = node.get("message")
            if not isinstance(raw, dict):
                continue
            author = raw.get("author") or {}
            role = author.get("role", "unknown") if isinstance(author, dict) else str(author)
            content_obj = raw.get("content", {})
            content = _content_text(content_obj)
            if not content.strip():
                continue
            messages.append(
                Message(
                    role=str(role),
                    content=content,
                    created_at=_timestamp(raw.get("create_time")),
                    metadata={
                        "node_id": node_id,
                        "recipient": raw.get("recipient"),
                        "status": raw.get("status"),
                        "content_type": content_obj.get("content_type")
                        if isinstance(content_obj, dict)
                        else None,
                    },
                )
            )
        if not messages:
            continue
        conversations.append(
            Conversation(
                conversation_id=str(item.get("conversation_id") or item.get("id") or index),
                title=str(item.get("title") or f"Conversation {index}"),
                source="chatgpt",
                messages=messages,
                created_at=_timestamp(item.get("create_time")),
                updated_at=_timestamp(item.get("update_time")),
                metadata={
                    key: value
                    for key, value in item.items()
                    if key not in {"mapping"}
                },
            )
        )
    return conversations
