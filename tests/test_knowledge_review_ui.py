import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from contextvault.knowledge_extraction import KnowledgeCandidate
from contextvault.knowledge_ui import KnowledgeReviewDialog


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
