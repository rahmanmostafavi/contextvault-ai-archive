"""Importer for Claude conversation exports."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contextvault.models import Conversation, Message


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [_text(part) for part in value]
        return "\n".join(part for part in parts if part.strip())
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            if key in value:
                result = _text(value[key])
                if result:
                    return result
    return ""


def _attachments(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    for item in raw:
        if isinstance(item, str):
            result.append(item)
        elif isinstance(item, dict):
            name = item.get("file_name") or item.get("filename") or item.get("name")
            if name:
                result.append(str(name))
    return result


def import_claude(path: Path) -> list[Conversation]:
    """Load Claude's conversations.json export into normalized conversations."""
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    items = data if isinstance(data, list) else data.get("conversations", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        raise ValueError("Claude export must contain a list of conversations.")

    conversations: list[Conversation] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("chat_messages"), list):
            continue
        messages: list[Message] = []
        for raw in item["chat_messages"]:
            if not isinstance(raw, dict):
                continue
            content = _text(raw.get("text", raw.get("content", "")))
            if not content.strip():
                continue
            sender = raw.get("sender") or raw.get("role") or "unknown"
            timestamp = raw.get("created_at")
            messages.append(
                Message(
                    role=str(sender),
                    content=content,
                    created_at=str(timestamp) if timestamp is not None else None,
                    attachments=_attachments(raw.get("attachments")),
                    metadata={
                        key: value
                        for key, value in raw.items()
                        if key not in {"text", "content", "attachments"}
                    },
                )
            )
        if not messages:
            continue
        conversations.append(
            Conversation(
                conversation_id=str(item.get("uuid") or item.get("id") or index),
                title=str(item.get("name") or item.get("title") or f"Conversation {index}"),
                source="claude",
                messages=messages,
                created_at=str(item["created_at"]) if item.get("created_at") is not None else None,
                updated_at=str(item["updated_at"]) if item.get("updated_at") is not None else None,
                metadata={
                    key: value
                    for key, value in item.items()
                    if key not in {"chat_messages"}
                },
            )
        )
    return conversations
