from contextvault.knowledge_duplicates import find_knowledge_relationships
from contextvault.storage import KnowledgeEntrySummary


def _entry(entry_id: int, title: str, content: str, kind: str = "decision"):
    return KnowledgeEntrySummary(
        entry_id=entry_id,
        kind=kind,
        title=title,
        content=content,
        status="active",
        importance=3,
        created_at="2026-01-01",
        updated_at="2026-01-01",
        source_count=0,
    )


def test_finds_normalized_exact_duplicates_without_mutating_entries():
    first = _entry(1, "Use SQLite!", "Keep all data local.")
    second = _entry(2, " use   sqlite ", "KEEP all data local")
    relationships = find_knowledge_relationships([first, second])
    assert len(relationships) == 1
    assert relationships[0].relationship == "duplicate"
    assert (relationships[0].first_entry_id, relationships[0].second_entry_id) == (1, 2)
    assert first.title == "Use SQLite!"
    assert second.content == "KEEP all data local"


def test_same_title_different_content_is_only_flagged_for_review():
    relationships = find_knowledge_relationships(
        [
            _entry(1, "Release date", "The release is planned for March."),
            _entry(2, "Release date", "The release is planned for April."),
        ]
    )
    assert len(relationships) == 1
    assert relationships[0].relationship == "review"
    assert "human review" in relationships[0].reason


def test_different_types_are_not_compared_as_duplicates_or_conflicts():
    relationships = find_knowledge_relationships(
        [
            _entry(1, "Release date", "March.", "event"),
            _entry(2, "Release date", "April.", "decision"),
        ]
    )
    assert relationships == []


def test_empty_input_and_distinct_titles_return_no_relationships():
    assert find_knowledge_relationships([]) == []
    assert find_knowledge_relationships(
        [_entry(1, "A", "One"), _entry(2, "B", "Two")]
    ) == []
