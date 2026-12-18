"""Desktop dialog for curating and searching personal knowledge entries."""

from __future__ import annotations

from PySide6.QtCore import Qt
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

from contextvault.storage import ArchiveStore, KnowledgeEntrySummary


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

    def _accept_if_valid(self) -> None:
        if not self.title_input.text().strip() or not self.content_input.toPlainText().strip():
            QMessageBox.warning(self, "Incomplete entry", "Title and content are required.")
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
        detail_layout.addWidget(self.detail_title)
        detail_layout.addWidget(self.detail_view, 1)
        splitter.addWidget(details)
        splitter.setSizes([360, 600])
        root.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self.add_button = QPushButton("Add")
        self.edit_button = QPushButton("Edit")
        self.delete_button = QPushButton("Delete")
        self.link_button = QPushButton("Link selected conversation")
        self.link_button.setEnabled(source_conversation is not None)
        close_button = QPushButton("Close")
        self.add_button.clicked.connect(self.add_entry)
        self.edit_button.clicked.connect(self.edit_entry)
        self.delete_button.clicked.connect(self.delete_entry)
        self.link_button.clicked.connect(self.link_current_conversation)
        close_button.clicked.connect(self.accept)
        actions.addWidget(self.add_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.link_button)
        actions.addStretch(1)
        actions.addWidget(close_button)
        root.addLayout(actions)
        self.refresh_entries()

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
                f"{entry.kind.title()} · {entry.title}\n"
                f"{entry.status.title()} · importance {entry.importance} · "
                f"{entry.source_count} source(s)"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry.entry_id)
            self.entry_list.addItem(item)
            if entry.entry_id == select_id:
                self.entry_list.setCurrentItem(item)
        if self.entry_list.count() == 0:
            self.detail_title.setText("No knowledge items")
            self.detail_view.clear()

    def show_selected_entry(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if current is None:
            return
        entry_id = int(current.data(Qt.ItemDataRole.UserRole))
        entry = self.store.get_knowledge_entry(entry_id)
        if entry is None:
            self.detail_title.setText("Knowledge item unavailable")
            self.detail_view.clear()
            return
        self.detail_title.setText(entry.title)
        sources = self.store.list_knowledge_sources(entry_id)
        source_lines = []
        for source in sources:
            location = (
                f"message {source.message_ordinal}"
                if source.message_ordinal is not None else "conversation"
            )
            source_lines.append(
                f"- {source.source} · {source.conversation_title} · {location} "
                f"· {source.status}"
            )
            if source.message_excerpt:
                source_lines.append(f"  {source.message_excerpt}")
        body = (
            f"Type: {entry.kind}\nStatus: {entry.status}\n"
            f"Importance: {entry.importance}\n\n{entry.content}\n\n"
            f"Sources ({len(sources)}):\n" + ("\n".join(source_lines) if source_lines else "No sources linked.")
        )
        self.detail_view.setPlainText(body)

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
            self, "Delete knowledge item",
            "Delete this knowledge item and its source links? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_knowledge_entry(entry_id)
            self.refresh_entries()

    def link_current_conversation(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None or self.source_conversation is None:
            return
        try:
            self.store.link_knowledge_source(
                entry_id, self.source_conversation[0], self.source_conversation[1]
            )
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, "Could not link source", str(exc))
            return
        self.show_selected_entry(self.entry_list.currentItem(), None)
