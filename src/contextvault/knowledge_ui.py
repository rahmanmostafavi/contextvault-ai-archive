"""Desktop dialog for curating and searching personal knowledge entries."""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from contextvault.i18n import apply_translations, current_language, translate
from contextvault.knowledge_duplicates import (
    KnowledgeRelationship,
    find_knowledge_relationships,
)
from contextvault.knowledge_extraction import (
    KnowledgeCandidate,
    extract_knowledge_candidates,
    save_knowledge_candidate,
)
from contextvault.storage import ArchiveStore, KnowledgeEntrySummary


class KnowledgeExtractionWorker(QThread):
    """Run local-model extraction without blocking the desktop interface."""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, database, source: str, external_id: str) -> None:
        super().__init__()
        self.database = database
        self.source = source
        self.external_id = external_id

    def run(self) -> None:
        try:
            candidates = extract_knowledge_candidates(
                self.database, self.source, self.external_id
            )
            self.completed.emit(candidates)
        except (ImportError, OSError, ValueError, TypeError, RuntimeError, sqlite3.Error) as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class KnowledgeEntryEditor(QDialog):
    """Validated editor for one manually curated knowledge item."""

    def __init__(
        self, parent: QWidget | None = None, entry: KnowledgeEntrySummary | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit knowledge item" if entry else "Add knowledge item")
        self.resize(560, 480)
        form = QFormLayout(self)

        self.kind_input = QComboBox()
        for value in ("decision", "task", "project", "note", "idea", "event"):
            self.kind_input.addItem(value.title(), value)
        self.title_input = QLineEdit()
        self.content_input = QTextEdit()
        self.status_input = QComboBox()
        for value in ("active", "completed", "archived", "superseded"):
            self.status_input.addItem(value.title(), value)
        self.importance_input = QSpinBox()
        self.importance_input.setRange(1, 5)
        self.importance_input.setValue(3)

        form.addRow("Type", self.kind_input)
        form.addRow("Title", self.title_input)
        form.addRow("Content", self.content_input)
        form.addRow("Status", self.status_input)
        form.addRow("Importance", self.importance_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        if entry is not None:
            self.kind_input.setCurrentIndex(self.kind_input.findData(entry.kind))
            self.title_input.setText(entry.title)
            self.content_input.setPlainText(entry.content)
            self.status_input.setCurrentIndex(self.status_input.findData(entry.status))
            self.importance_input.setValue(entry.importance)
        apply_translations(self, current_language())

    def _accept_if_valid(self) -> None:
        if not self.title_input.text().strip() or not self.content_input.toPlainText().strip():
            QMessageBox.warning(self, translate("Incomplete entry"), translate("Title and content are required."))
            return
        self.accept()

    def values(self) -> tuple[str, str, str, str, int]:
        return (
            str(self.kind_input.currentData()),
            self.title_input.text().strip(),
            self.content_input.toPlainText().strip(),
            str(self.status_input.currentData()),
            self.importance_input.value(),
        )


class KnowledgeReviewDialog(QDialog):
    """Require explicit item-by-item approval before extracted knowledge is saved."""

    def __init__(self, candidates: list[KnowledgeCandidate], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Review extracted knowledge")
        self.resize(820, 560)
        self.selected_candidates: list[KnowledgeCandidate] = []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            translate("Review the suggestions. Nothing is saved until you select items and confirm.")
        ))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.candidate_list = QListWidget()
        self.candidate_list.currentItemChanged.connect(self.show_candidate)
        for candidate in candidates:
            item = QListWidgetItem(
                f"{translate(candidate.kind.title())} · {candidate.title} · "
                f"{candidate.confidence:.0%} {translate('Confidence').lower()}"
            )
            item.setData(Qt.ItemDataRole.UserRole, candidate)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.candidate_list.addItem(item)
        splitter.addWidget(self.candidate_list)
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(False)
        splitter.addWidget(self.preview)
        splitter.setSizes([350, 450])
        layout.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        select_all = QPushButton("Select all")
        save = QPushButton("Save selected")
        cancel = QPushButton("Cancel")
        select_all.clicked.connect(self.select_all)
        save.clicked.connect(self.accept_selected)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(select_all)
        buttons.addStretch(1)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        apply_translations(self, current_language())

    def show_candidate(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if current is None:
            self.preview.clear()
            return
        candidate = current.data(Qt.ItemDataRole.UserRole)
        ordinals = ", ".join(str(value) for value in candidate.message_ordinals)
        self.preview.setPlainText(
            f"{translate('Type')}: {translate(candidate.kind.title())}\n"
            f"{translate('Importance')}: {candidate.importance}\n"
            f"{translate('Confidence')}: {candidate.confidence:.0%}\n"
            f"{translate('Source messages')}: {ordinals}\n\n{candidate.content}"
        )

    def select_all(self) -> None:
        for index in range(self.candidate_list.count()):
            self.candidate_list.item(index).setCheckState(Qt.CheckState.Checked)

    def accept_selected(self) -> None:
        self.selected_candidates = [
            self.candidate_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.candidate_list.count())
            if self.candidate_list.item(index).checkState() == Qt.CheckState.Checked
        ]
        if not self.selected_candidates:
            QMessageBox.information(
                self, translate("Nothing selected"),
                translate("Select at least one candidate to save."),
            )
            return
        self.accept()


class KnowledgeRelationshipsDialog(QDialog):
    """Show possible duplicate and same-title knowledge relationships without mutation."""

    def __init__(
        self, relationships: list[KnowledgeRelationship],
        entries: list[KnowledgeEntrySummary],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Review possible duplicates")
        self.resize(760, 480)
        titles = {entry.entry_id: entry.title for entry in entries}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            translate("These are review suggestions only. No knowledge items will be changed.")
        ))
        self.relationship_list = QListWidget()
        for relationship in relationships:
            first = titles.get(relationship.first_entry_id, str(relationship.first_entry_id))
            second = titles.get(relationship.second_entry_id, str(relationship.second_entry_id))
            kind = translate("Exact duplicate") if relationship.relationship == "duplicate" else translate("Needs review")
            item = QListWidgetItem(f"{kind}: {first}  ↔  {second}")
            item.setData(Qt.ItemDataRole.UserRole, relationship)
            self.relationship_list.addItem(item)
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(False)
        self.relationship_list.currentItemChanged.connect(self._show_relationship)
        layout.addWidget(self.relationship_list, 1)
        layout.addWidget(self.details)
        if not relationships:
            self.relationship_list.addItem(
                translate("No possible duplicates or same-title differences were found.")
            )
        else:
            self.relationship_list.setCurrentRow(0)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        apply_translations(self, current_language())

    def _show_relationship(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if current is None:
            self.details.clear()
            return
        relationship = current.data(Qt.ItemDataRole.UserRole)
        if relationship is None:
            self.details.clear()
            return
        self.details.setPlainText(translate(relationship.reason))


class KnowledgeManagerDialog(QDialog):
    """Search, curate, and inspect personal knowledge with source provenance."""

    def __init__(
        self,
        store: ArchiveStore,
        parent: QWidget | None = None,
        source_conversation: tuple[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.source_conversation = source_conversation
        self.extraction_worker: KnowledgeExtractionWorker | None = None
        self.setWindowTitle("ContextVault — Personal knowledge")
        self.resize(980, 650)

        root = QVBoxLayout(self)
        filters = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search personal knowledge…")
        self.search_input.returnPressed.connect(self.refresh_entries)
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("All types", None)
        for value in ("decision", "task", "project", "note", "idea", "event"):
            self.kind_filter.addItem(value.title(), value)
        self.status_filter = QComboBox()
        self.status_filter.addItem("All statuses", None)
        for value in ("active", "completed", "archived", "superseded"):
            self.status_filter.addItem(value.title(), value)
        search_button = QPushButton("Search")
        search_button.clicked.connect(self.refresh_entries)
        filters.addWidget(self.search_input, 1)
        filters.addWidget(self.kind_filter)
        filters.addWidget(self.status_filter)
        filters.addWidget(search_button)
        root.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.entry_list = QListWidget()
        self.entry_list.currentItemChanged.connect(self.show_selected_entry)
        splitter.addWidget(self.entry_list)

        details = QWidget()
        detail_layout = QVBoxLayout(details)
        self.detail_title = QLabel("Select a knowledge item")
        self.detail_title.setWordWrap(True)
        self.detail_view = QTextBrowser()
        self.detail_view.setOpenExternalLinks(False)
        self.source_list = QListWidget()
        self.source_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.unlink_source_button = QPushButton("Unlink selected source")
        self.unlink_source_button.setEnabled(False)
        self.source_list.currentItemChanged.connect(
            lambda current, _previous: self.unlink_source_button.setEnabled(current is not None)
        )
        self.unlink_source_button.clicked.connect(self.unlink_selected_source)
        detail_layout.addWidget(self.detail_title)
        detail_layout.addWidget(self.detail_view, 1)
        detail_layout.addWidget(self.source_list)
        detail_layout.addWidget(self.unlink_source_button)
        splitter.addWidget(details)
        splitter.setSizes([360, 600])
        root.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self.add_button = QPushButton("Add")
        self.edit_button = QPushButton("Edit")
        self.delete_button = QPushButton("Delete")
        self.link_button = QPushButton("Link selected conversation")
        self.link_button.setEnabled(source_conversation is not None)
        self.extract_button = QPushButton("Extract from conversation")
        self.extract_button.setEnabled(source_conversation is not None)
        self.relationships_button = QPushButton("Review duplicates")
        close_button = QPushButton("Close")
        self.add_button.clicked.connect(self.add_entry)
        self.edit_button.clicked.connect(self.edit_entry)
        self.delete_button.clicked.connect(self.delete_entry)
        self.link_button.clicked.connect(self.link_current_conversation)
        self.extract_button.clicked.connect(self.extract_from_current_conversation)
        self.relationships_button.clicked.connect(self.review_relationships)
        close_button.clicked.connect(self.accept)
        actions.addWidget(self.add_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.link_button)
        actions.addWidget(self.extract_button)
        actions.addWidget(self.relationships_button)
        actions.addStretch(1)
        actions.addWidget(close_button)
        root.addLayout(actions)
        self.refresh_entries()

    def review_relationships(self) -> None:
        entries = self.store.list_knowledge_entries(limit=1000, offset=0)
        relationships = find_knowledge_relationships(entries)
        dialog = KnowledgeRelationshipsDialog(relationships, entries, self)
        dialog.exec()

    def _selected_entry_id(self) -> int | None:
        item = self.entry_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def refresh_entries(self, select_id: int | None = None) -> None:
        entries = self.store.list_knowledge_entries(
            query=self.search_input.text().strip() or None,
            kind=self.kind_filter.currentData(),
            status=self.status_filter.currentData(),
        )
        self.entry_list.clear()
        for entry in entries:
            item = QListWidgetItem(
                f"{translate(entry.kind.title())} · {entry.title}\n"
                f"{translate(entry.status.title())} · {translate('Importance').lower()} {entry.importance} · "
                f"{entry.source_count} {translate('Sources').lower()}"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry.entry_id)
            self.entry_list.addItem(item)
            if entry.entry_id == select_id:
                self.entry_list.setCurrentItem(item)
        if self.entry_list.count() == 0:
            self.detail_title.setText("No knowledge items")
            self.detail_view.clear()
        apply_translations(self, current_language())

    def show_selected_entry(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if current is None:
            self.source_list.clear()
            self.unlink_source_button.setEnabled(False)
            return
        entry_id = int(current.data(Qt.ItemDataRole.UserRole))
        entry = self.store.get_knowledge_entry(entry_id)
        if entry is None:
            self.detail_title.setText(translate("Knowledge item unavailable"))
            self.detail_view.clear()
            return
        self.detail_title.setText(entry.title)
        sources = self.store.list_knowledge_sources(entry_id)
        source_lines = []
        self.source_list.clear()
        for source in sources:
            location = (
                f"message {source.message_ordinal}"
                if source.message_ordinal is not None else "conversation"
            )
            source_item = QListWidgetItem(
                f"{source.source} · {source.conversation_title} · {location} · {source.status}"
            )
            source_item.setData(Qt.ItemDataRole.UserRole, source.source_id)
            self.source_list.addItem(source_item)
            source_lines.append(
                f"- {source.source} · {source.conversation_title} · {location} "
                f"· {source.status}"
            )
            if source.message_excerpt:
                source_lines.append(f"  {source.message_excerpt}")
        body = (
            f"{translate('Type')}: {translate(entry.kind.title())}\n"
            f"{translate('Status')}: {translate(entry.status.title())}\n"
            f"{translate('Importance')}: {entry.importance}\n\n{entry.content}\n\n"
            f"{translate('Sources')} ({len(sources)}):\n"
            + ("\n".join(source_lines) if source_lines else translate("No sources linked."))
        )
        self.detail_view.setPlainText(body)
        self.unlink_source_button.setEnabled(self.source_list.currentItem() is not None)

    def unlink_selected_source(self) -> None:
        entry_id = self._selected_entry_id()
        source_item = self.source_list.currentItem()
        if entry_id is None or source_item is None:
            return
        answer = QMessageBox.question(
            self,
            translate("Unlink selected source"),
            translate("Remove this source link? The knowledge item will be kept."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        source_id = int(source_item.data(Qt.ItemDataRole.UserRole))
        self.store.unlink_knowledge_source(entry_id, source_id)
        self.show_selected_entry(self.entry_list.currentItem(), None)
        self.refresh_entries(select_id=entry_id)

    def add_entry(self) -> None:
        editor = KnowledgeEntryEditor(self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        kind, title, content, status, importance = editor.values()
        entry_id = self.store.create_knowledge_entry(
            kind, title, content, status=status, importance=importance
        )
        self.refresh_entries(select_id=entry_id)

    def edit_entry(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None:
            return
        entry = self.store.get_knowledge_entry(entry_id)
        if entry is None:
            return
        editor = KnowledgeEntryEditor(self, entry)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        kind, title, content, status, importance = editor.values()
        self.store.update_knowledge_entry(
            entry_id, kind=kind, title=title, content=content,
            status=status, importance=importance,
        )
        self.refresh_entries(select_id=entry_id)

    def delete_entry(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None:
            return
        answer = QMessageBox.question(
            self, translate("Delete knowledge item"),
            translate("Delete this knowledge item and its source links? This cannot be undone."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_knowledge_entry(entry_id)
            self.refresh_entries()

    def extract_from_current_conversation(self) -> None:
        if self.source_conversation is None:
            return
        if self.extraction_worker is not None and self.extraction_worker.isRunning():
            return
        source, external_id = self.source_conversation
        self.extract_button.setEnabled(False)
        self.extract_button.setText("Extracting…")
        apply_translations(self, current_language())
        self.extraction_worker = KnowledgeExtractionWorker(
            self.store.path, source, external_id
        )
        self.extraction_worker.completed.connect(self._extraction_completed)
        self.extraction_worker.failed.connect(self._extraction_failed)
        self.extraction_worker.finished.connect(self._extraction_finished)
        self.extraction_worker.start()

    def _extraction_completed(self, candidates: list[KnowledgeCandidate]) -> None:
        if not candidates:
            QMessageBox.information(
                self, translate("No knowledge found"),
                translate("The local model did not identify durable knowledge in this conversation.")
            )
            return
        review = KnowledgeReviewDialog(candidates, self)
        if review.exec() != QDialog.DialogCode.Accepted:
            return
        source, external_id = self.source_conversation
        saved = 0
        try:
            for candidate in review.selected_candidates:
                save_knowledge_candidate(self.store, source, external_id, candidate)
                saved += 1
        except (ValueError, KeyError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Could not save knowledge"), str(exc))
            self.refresh_entries()
            return
        self.refresh_entries()
        QMessageBox.information(
            self, translate("Knowledge saved"), translate("Saved {count} approved knowledge item(s).").format(count=saved)
        )

    def _extraction_failed(self, error: str) -> None:
        QMessageBox.warning(self, translate("Knowledge extraction failed"), error)

    def _extraction_finished(self) -> None:
        self.extraction_worker = None
        self.extract_button.setText("Extract from conversation")
        self.extract_button.setEnabled(self.source_conversation is not None)
        apply_translations(self, current_language())

    def closeEvent(self, event) -> None:
        if self.extraction_worker is not None and self.extraction_worker.isRunning():
            QMessageBox.warning(
                self, translate("Extraction in progress"),
                translate("Wait for local knowledge extraction to finish before closing this window.")
            )
            event.ignore()
            return
        super().closeEvent(event)

    def link_current_conversation(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None or self.source_conversation is None:
            return
        try:
            self.store.link_knowledge_source(
                entry_id, self.source_conversation[0], self.source_conversation[1]
            )
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, translate("Could not link source"), str(exc))
            return
        self.show_selected_entry(self.entry_list.currentItem(), None)
