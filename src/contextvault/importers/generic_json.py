import json
from pathlib import Path
from typing import Any

from contextvault.models import Conversation, Message


def _text_from_content(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        chunks: list[str] = []
        for item in value:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict):
                for key in ("text", "content", "value"):
                    if isinstance(item.get(key), str):
                        chunks.append(item[key])
                        break
        return "\n".join(chunks)
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            if isinstance(value.get(key), str):
                return value[key]
    return ""


def _messages_from_list(items: Any) -> list[Message]:
    messages: list[Message] = []
    if not isinstance(items, list):
        return messages
    for item in items:
        if not isinstance(item, dict):
            continue
        role = item.get("role") or item.get("sender") or item.get("author") or item.get("speaker") or "unknown"
        if isinstance(role, dict):
            role = role.get("role") or role.get("name") or "unknown"
        content = item.get("content", item.get("text", item.get("message", "")))
        if isinstance(content, dict):
            content = content.get("text", content.get("content", content))
        text = _text_from_content(content)
        if not text.strip():
            continue
        timestamp = item.get("created_at") or item.get("timestamp") or item.get("date") or item.get("updated_at")
        messages.append(
            Message(
                role=str(role),
                content=text,
                created_at=str(timestamp) if timestamp is not None else None,
                metadata={
                    key: value
                    for key, value in item.items()
                    if key not in {"content", "text", "message"}
                },
            )
        )
    return messages


def _conversation_candidates(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("conversations", "chats", "threads", "items", "data"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if any(key in data for key in ("messages", "chat_messages", "mapping")):
            return [data]
    return []


def import_json(path: Path) -> list[Conversation]:
    """Best-effort generic JSON importer; platform-specific adapters will follow."""
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    conversations: list[Conversation] = []
    for index, item in enumerate(_conversation_candidates(data), start=1):
        raw_messages = item.get("messages", item.get("chat_messages"))
        if raw_messages is None and isinstance(item.get("mapping"), dict):
            raw_messages = list(item["mapping"].values())
        messages = _messages_from_list(raw_messages)
        if not messages:
            continue
        title = item.get("title") or item.get("name") or f"Conversation {index}"
        cid = item.get("uuid") or item.get("id") or item.get("conversation_id") or str(index)
        created = item.get("created_at") or item.get("created") or item.get("date_created")
        updated = item.get("updated_at") or item.get("modified_at")
        conversations.append(
            Conversation(
                conversation_id=str(cid),
                title=str(title),
                source="generic-json",
                messages=messages,
                created_at=str(created) if created is not None else None,
                updated_at=str(updated) if updated is not None else None,
                metadata={
                    key: value
                    for key, value in item.items()
                    if key not in {"messages", "chat_messages"}
                },
            )
        )
    return conversations
