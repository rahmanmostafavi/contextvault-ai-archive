""""Deterministic, review-only duplicate and possible-conflict detection."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from contextvault.storage import KnowledgeEntrySummary


@dataclass(frozen=True, slots=True)
class KnowledgeRelationship:
    """A pair of knowledge entries that may need human review."""

    first_entry_id: int
    second_entry_id: int
    relationship: str
    reason: str


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = "".join(
        character for character in normalized
        if not unicodedata.category(character).startswith("P")
    )
    return re.sub(r"\\s+", " ", normalized).strip()


def find_knowledge_relationships(
    entries: Iterable[KnowledgeEntrySummary],
) -> list[KnowledgeRelationship]:
    """Find exact duplicates and same-title disagreements without modifying data.

    Same-title entries with different content are only flagged for review; this
    function deliberately does not claim that they are factual contradictions.
    """
    items = list(entries)
    relationships: list[KnowledgeRelationship] = []
    for index, first in enumerate(items):
        first_title = _normalize(first.title)
        first_content = _normalize(first.content)
        for second in items[index + 1 :]:
            if first.kind != second.kind:
                continue
            second_title = _normalize(second.title)
            second_content = _normalize(second.content)
            if first_title == second_title and first_content == second_content:
                relationships.append(
                    KnowledgeRelationship(
                        first.entry_id,
                        second.entry_id,
                        "duplicate",
                        "Same type, normalized title, and normalized content.",
                    )
                )
            elif first_title and first_title == second_title and first_content != second_content:
                relationships.append(
                    KnowledgeRelationship(
                        first.entry_id,
                        second.entry_id,
                        "review",
                        "Same type and normalized title, but different content; human review required.",
                    )
                )
    return relationships
"