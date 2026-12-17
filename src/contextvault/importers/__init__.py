import json
from pathlib import Path
from typing import Any

from contextvault.models import Conversation

from .chatgpt import import_chatgpt
from .claude import import_claude
from .contextvault import import_contextvault
from .generic_json import import_json


def import_archive(path: Path) -> list[Conversation]:
    """Detect a supported export format and import its conversations."""
    with path.open("r", encoding="utf-8-sig") as file:
        data: Any = json.load(file)
    if isinstance(data, dict) and data.get("format") == "contextvault":
        return import_contextvault(path)
    items = data if isinstance(data, list) else data.get("conversations", []) if isinstance(data, dict) else []
    if isinstance(items, list):
        if any(isinstance(item, dict) and isinstance(item.get("mapping"), dict) for item in items):
            return import_chatgpt(path)
        if any(isinstance(item, dict) and isinstance(item.get("chat_messages"), list) for item in items):
            return import_claude(path)
    return import_json(path)


__all__ = [
    "import_archive",
    "import_chatgpt",
    "import_claude",
    "import_contextvault",
    "import_json",
]
