"""Pre-import diagnostics for supported AI conversation exports."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from contextvault.importers import import_archive


@dataclass(slots=True)
class ImportDiagnostics:
    """A read-only summary of what an export contains and what the importer detects."""

    source: str
    input_conversations: int
    detected_conversations: int
    skipped_conversations: int
    detected_messages: int
    attachments: int
    invalid_timestamps: int
    duplicate_ids: int
    warnings: list[str] = field(default_factory=list)


def _records(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        records = data.get("conversations")
        return records if isinstance(records, list) else []
    return []


def _valid_timestamp(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, (int, float)):
        try:
            datetime.fromtimestamp(value)
            return True
        except (OverflowError, OSError, ValueError):
            return False
    if not isinstance(value, str):
        return False
    candidate = value.strip()
    if not candidate:
        return True
    try:
        datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def inspect_import(path: Path) -> ImportDiagnostics:
    """Inspect an export without modifying an archive database."""
    with path.open("r", encoding="utf-8-sig") as file:
        raw = json.load(file)

    records = _records(raw)
    conversations = import_archive(path)
    source = conversations[0].source if conversations else "unknown"
    message_count = sum(len(conversation.messages) for conversation in conversations)
    attachment_count = sum(
        len(message.attachments)
        for conversation in conversations
        for message in conversation.messages
    )

    ids = [
        str(record.get("uuid") or record.get("conversation_id") or record.get("id"))
        for record in records
        if isinstance(record, dict)
        and (record.get("uuid") or record.get("conversation_id") or record.get("id")) is not None
    ]
    duplicate_count = sum(count - 1 for count in Counter(ids).values() if count > 1)

    invalid_timestamps = 0
    for conversation in conversations:
        for timestamp in (conversation.created_at, conversation.updated_at):
            if not _valid_timestamp(timestamp):
                invalid_timestamps += 1
        for message in conversation.messages:
            if not _valid_timestamp(message.created_at):
                invalid_timestamps += 1

    skipped = max(0, len(records) - len(conversations))
    warnings: list[str] = []
    if not records:
        warnings.append("No conversation records were found in the input structure.")
    if skipped:
        warnings.append(f"{skipped} input conversation record(s) were not imported.")
    if invalid_timestamps:
        warnings.append(f"{invalid_timestamps} timestamp value(s) could not be parsed.")
    if duplicate_count:
        warnings.append(f"{duplicate_count} duplicate conversation ID occurrence(s) were found.")
    if attachment_count:
        warnings.append(
            "Attachment references were detected; binary attachment files are not copied "
            "into the archive by this importer."
        )

    return ImportDiagnostics(
        source=source,
        input_conversations=len(records),
        detected_conversations=len(conversations),
        skipped_conversations=skipped,
        detected_messages=message_count,
        attachments=attachment_count,
        invalid_timestamps=invalid_timestamps,
        duplicate_ids=duplicate_count,
        warnings=warnings,
    )
