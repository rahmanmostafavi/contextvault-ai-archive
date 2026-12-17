"""Importer for ContextVault's versioned normalized JSON archive."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contextvault.models import Conversation, Message

_SUPPORTED_VERSION = 1


def import_contextvault(path: Path) -> list[Conversation]:
    """Load a ContextVault JSON archive while preserving source and metadata."""
    with path.open("r", encoding="utf-8-sig") as file:
        data: Any = json.load(file)
    if not isinstance(data, dict) or data.get("format") != "contextvault":
        raise ValueError("File is not a ContextVault archive.")
    version = data.get("format_version")
    if version != _SUPPORTED_VERSION:
        raise ValueError(f"Unsupported ContextVault archive version: {version!r}.")
    items = data.get("conversations")
    if not isinstance(items, list):
        raise TypeError("ContextVault archive must contain a conversations list.")

    conversations: list[Conversation] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_messages = item.get("messages", [])
        if not isinstance(raw_messages, list):
            raise TypeError("Conversation messages must be a list.")
        messages: list[Message] = []
        for raw in raw_messages:
            if not isinstance(raw, dict):
                continue
            content = raw.get("content")
            role = raw.get("role")
            if not isinstance(content, str) or not isinstance(role, str):
                continue
            attachments = raw.get("attachments", [])
            metadata = raw.get("metadata", {})
            messages.append(
                Message(
                    role=role,
                    content=content,
                    created_at=raw.get("created_at"),
                    attachments=[str(value) for value in attachments]
                    if isinstance(attachments, list)
                    else [],
                    metadata=metadata if isinstance(metadata, dict) else {},
                )
            )
        metadata = item.get("metadata", {})
        conversations.append(
            Conversation(
                conversation_id=str(item.get("conversation_id") or ""),
                title=str(item.get("title") or "Untitled conversation"),
                source=str(item.get("source") or "unknown"),
                messages=messages,
                created_at=item.get("created_at"),
                updated_at=item.get("updated_at"),
                metadata=metadata if isinstance(metadata, dict) else {},
            )
        )
    return conversations
