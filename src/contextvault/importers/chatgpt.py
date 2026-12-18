"""Importer for ChatGPT conversations.json exports."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contextvault.models import Conversation, Message


def _timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=UTC).isoformat()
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
    ordered = sorted(enumerate(nodes), key=lambda pair: (sort_key(pair[1]), pair[0]))
    return [node for _, node in ordered]


_ATTACHMENT_CONTAINER_KEYS = {
    "attachments", "files", "file", "file_reference",
    "image_asset_pointer", "audio_asset_pointer", "video_asset_pointer",
}
_ATTACHMENT_NAME_KEYS = {"file_name", "filename", "original_name"}
_ATTACHMENT_POINTER_KEYS = {"asset_pointer", "file_id", "attachment_id"}


def _attachment_references(value: Any) -> list[str]:
    """Collect explicit file references without treating ordinary message text as files."""
    references: list[str] = []

    def add(candidate: Any) -> None:
        if isinstance(candidate, str):
            cleaned = candidate.strip()
            if cleaned and cleaned not in references:
                references.append(cleaned)

    def visit(node: Any, in_attachment: bool = False) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item, in_attachment)
            return
        if not isinstance(node, dict):
            if in_attachment:
                add(node)
            return
        node_type = str(node.get("content_type") or node.get("type") or "").casefold()
        node_is_attachment = in_attachment or any(
            marker in node_type
            for marker in ("image_asset", "audio_asset", "video_asset", "file")
        )
        for key, child in node.items():
            normalized = str(key).casefold()
            if normalized in _ATTACHMENT_NAME_KEYS or (
                normalized in _ATTACHMENT_POINTER_KEYS and node_is_attachment
            ):
                add(child)
            elif normalized in _ATTACHMENT_CONTAINER_KEYS:
                visit(child, True)
            elif isinstance(child, (dict, list)):
                visit(child, node_is_attachment)

    visit(value)
    return references


def _clean_export_text(value: str) -> str:
    """Remove standalone unsupported-device placeholder lines from exported text."""
    placeholder = "This block is not supported on your current device yet."
    invisible = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")
    return "\\n".join(
        line
        for line in value.splitlines()
        if line.translate(invisible).strip() != placeholder
    ).strip()

def import_chatgpt(path: Path) -> list[Conversation]:
    """Load ChatGPT's conversations.json export, including its message-node mapping."""
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    items = data if isinstance(data, list) else data.get("conversations", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        raise TypeError("ChatGPT export must contain a list of conversations.")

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
            content = _clean_export_text(_content_text(content_obj))
            attachment_refs = _attachment_references(raw)
            if not content.strip() and not attachment_refs:
                continue
            messages.append(
                Message(
                    role=str(role),
                    content=content,
                    created_at=_timestamp(raw.get("create_time")),
                    attachments=attachment_refs,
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
