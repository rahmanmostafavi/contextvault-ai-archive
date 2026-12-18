import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from contextvault.knowledge_duplicates import KnowledgeRelationship
from contextvault.knowledge_extraction import KnowledgeCandidate
from contextvault.knowledge_ui import KnowledgeRelationshipsDialog, KnowledgeReviewDialog
from contextvault.storage import KnowledgeEntrySummary


def test_knowledge_review_requires_explicit_selection_before_acceptance() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    candidates = [
        KnowledgeCandidate(
            kind="decision",
            title="Use SQLite",
            content="The project selected SQLite.",
            importance=4,
            confidence=0.9,
            message_ordinals=(2, 4),
        ),
        KnowledgeCandidate(
            kind="task",
            title="Prepare release notes",
            content="Prepare release notes before launch.",
            importance=3,
            confidence=0.8,
            message_ordinals=(5,),
        ),
    ]

    dialog = KnowledgeReviewDialog(candidates)
    assert all(
        dialog.candidate_list.item(index).checkState() == Qt.CheckState.Unchecked
        for index in range(dialog.candidate_list.count())
    )

    dialog.candidate_list.setCurrentRow(1)
    dialog.candidate_list.item(1).setCheckState(Qt.CheckState.Checked)
    dialog.accept_selected()

    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.selected_candidates == [candidates[1]]
    assert "Source messages: 5" in dialog.preview.toPlainText()

    dialog.close()
    application.processEvents()


def _knowledge_entry(entry_id: int, title: str, content: str) -> KnowledgeEntrySummary:
    return KnowledgeEntrySummary(
        entry_id=entry_id,
        kind="decision",
        title=title,
        content=content,
        status="active",
        importance=3,
        created_at="2026-01-01",
        updated_at="2026-01-01",
        source_count=0,
    )


def test_relationship_dialog_displays_review_suggestions_without_mutation() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    entries = [
        _knowledge_entry(1, "Local storage", "Keep data local."),
        _knowledge_entry(2, "Local storage", "Encrypt local backups."),
    ]
    original_contents = [entry.content for entry in entries]
    relationships = [
        KnowledgeRelationship(
            first_entry_id=1,
            second_entry_id=2,
            relationship="review",
            reason="Same title, different content; human review required.",
        )
    ]

    dialog = KnowledgeRelationshipsDialog(relationships, entries)

    assert dialog.relationship_list.count() == 1
    assert "Local storage" in dialog.relationship_list.item(0).text()
    assert "human review required" in dialog.details.toPlainText()
    assert [entry.content for entry in entries] == original_contents
    assert entries[0].content != entries[1].content

    dialog.close()
    application.processEvents()


def test_relationship_dialog_handles_no_matches() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])

    dialog = KnowledgeRelationshipsDialog([], [])

    assert dialog.relationship_list.count() == 1
    assert "No possible duplicates" in dialog.relationship_list.item(0).text()
    assert dialog.details.toPlainText() == ""

    dialog.close()
    application.processEvents()
