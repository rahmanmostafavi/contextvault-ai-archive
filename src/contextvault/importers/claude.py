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


def _attachments(raw_attachments: Any, raw_files: Any) -> list[str]:
    """Collect Claude attachment names and stable file UUID references."""
    result: list[str] = []

    def add(value: str) -> None:
        cleaned = value.strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)

    for collection in (raw_attachments, raw_files):
        if not isinstance(collection, list):
            continue
        for item in collection:
            if isinstance(item, str):
                add(item)
                continue
            if not isinstance(item, dict):
                continue

            name = (
                item.get("file_name")
                or item.get("filename")
                or item.get("name")
            )
            if name:
                add(str(name))

            file_uuid = item.get("file_uuid")
            if file_uuid:
                add(f"file_uuid:{file_uuid}")

    return result


def _clean_export_text(value: str) -> str:
    """Remove standalone unsupported-device placeholder lines from exported text."""
    placeholder = "This block is not supported on your current device yet."
    invisible = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")
    return "\\n".join(
        line
        for line in value.splitlines()
        if line.translate(invisible).strip() != placeholder
    ).strip()

def import_claude(path: Path) -> list[Conversation]:
    """Load Claude's conversations.json export into normalized conversations."""
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    items = data if isinstance(data, list) else data.get("conversations", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        raise TypeError("Claude export must contain a list of conversations.")

    conversations: list[Conversation] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("chat_messages"), list):
            continue
        messages: list[Message] = []
        for raw in item["chat_messages"]:
            if not isinstance(raw, dict):
                continue
            content = _clean_export_text(_text(raw.get("text", raw.get("content", ""))))
            attachment_refs = _attachments(raw.get("attachments"), raw.get("files"))
            if not content.strip() and not attachment_refs:
                continue
            sender = raw.get("sender") or raw.get("role") or "unknown"
            timestamp = raw.get("created_at")
            messages.append(
                Message(
                    role=str(sender),
                    content=content,
                    created_at=str(timestamp) if timestamp is not None else None,
                    attachments=attachment_refs,
                    metadata={
                        key: value
                        for key, value in raw.items()
                        if key not in {"text", "content"}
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
