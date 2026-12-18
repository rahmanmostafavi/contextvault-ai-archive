"""PySide6 desktop application for browsing a local ContextVault archive."""

from __future__ import annotations

import html
import sqlite3
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QFont, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from contextvault.exporters.html import export_html
from contextvault.exporters.json_archive import export_json
from contextvault.exporters.markdown import export_markdown
from contextvault.i18n import (
    LANGUAGE_NAMES,
    SUPPORTED_LANGUAGES,
    apply_translations,
    current_language,
    set_current_language,
    translate,
)
from contextvault.importers import import_archive
from contextvault.knowledge_ui import KnowledgeManagerDialog
from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore

DEFAULT_DATABASE = Path.home() / ".contextvault" / "archive.sqlite3"


def _render_message_paragraph(paragraph: str) -> str:
    """Render one message paragraph with direction inferred from its first strong character."""
    escaped = html.escape(paragraph)
    first_strong = next((char for char in paragraph if char.isalpha()), "")
    direction = "rtl" if first_strong and "\u0590" <= first_strong <= "\u08ff" else "ltr"
    alignment = "right" if direction == "rtl" else "left"
    return (
        f'<p dir="{direction}" style="text-align:{alignment};'
        f'unicode-bidi:plaintext">{escaped}</p>'
    )


def _apply_message_block_directions(document) -> None:
    """Set real Qt paragraph direction because QTextBrowser normalizes HTML dir attributes."""
    block = document.begin()
    while block.isValid():
        paragraph = block.text()
        first_strong = next((char for char in paragraph if char.isalpha()), "")
        rtl = bool(first_strong and "\\u0590" <= first_strong <= "\\u08ff")
        block_format = QTextBlockFormat(block.blockFormat())
        block_format.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        block_format.setAlignment(
            Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
        )
        QTextCursor(block).setBlockFormat(block_format)
        block = block.next()


class ImportWorker(QThread):
    """Run parsing and transactional persistence outside the UI thread."""

    completed = Signal(int, int, int, int, str)
    failed = Signal(str)

    def __init__(self, source: Path, database: Path) -> None:
        super().__init__()
        self.source = source
        self.database = database

    def run(self) -> None:
        try:
            conversations = import_archive(self.source)
            store = ArchiveStore(self.database)
            summary = store.import_conversations(conversations)
            conversation_count, message_count = store.counts()
            self.completed.emit(
                summary.added, summary.updated, summary.unchanged, conversation_count,
                translate("{count} messages").format(count=message_count),
            )
        except (OSError, ValueError, TypeError, sqlite3.Error, RuntimeError) as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class ArchiveAskWorker(QThread):
    """Run semantic retrieval and local-model Q&A without blocking the desktop UI."""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, database: Path, question: str) -> None:
        super().__init__()
        self.database = database
        self.question = question

    def run(self) -> None:
        try:
            from contextvault.qa import ask_archive

            self.completed.emit(ask_archive(self.database, self.question))
        except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class ContextVaultWindow(QMainWindow):
    """Main archive browser window."""

    def __init__(self, database: Path = DEFAULT_DATABASE) -> None:
        super().__init__()
        self.database = database
        self.language = current_language()
        self.store = ArchiveStore(database)
        self.current_selection: tuple[str, str] | None = None
        self.current_database_id: int | None = None
        self.current_conversation: Conversation | None = None
        self.import_worker: ImportWorker | None = None
        self.ask_worker: ArchiveAskWorker | None = None
        self._attachment_tempdir = tempfile.TemporaryDirectory(
            prefix="contextvault-attachments-", ignore_cleanup_errors=True
        )
        self.conversation_page_size = 100
        self.conversation_offset = 0
        self.has_more_conversations = False

        self.setWindowTitle("ContextVault — AI Conversation Archive")
        self.resize(1180, 760)
        self.setMinimumSize(820, 560)
        self._build_ui()
        self._apply_style()
        self.refresh_conversations()
        apply_translations(self, self.language)

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        header = QHBoxLayout()
        brand = QVBoxLayout()
        title = QLabel("ContextVault")
        title.setObjectName("appTitle")
        subtitle = QLabel("Your conversations. Stored locally. Searchable anytime.")
        subtitle.setObjectName("subtitle")
        brand.addWidget(title)
        brand.addWidget(subtitle)
        header.addLayout(brand)
        header.addStretch(1)
        language_label = QLabel("Language")
        self.language_selector = QComboBox()
        self.language_selector.setObjectName("languageSelector")
        for code in SUPPORTED_LANGUAGES:
            self.language_selector.addItem(LANGUAGE_NAMES[code], code)
        self.language_selector.setCurrentIndex(
            self.language_selector.findData(self.language)
        )
        self.language_selector.currentIndexChanged.connect(self.change_language)
        header.addWidget(language_label)
        header.addWidget(self.language_selector)

        self.import_button = QPushButton("Import archive")
        self.import_button.setObjectName("primaryButton")
        self.import_button.clicked.connect(self.import_archive)
        self.export_button = QPushButton("Export selected")
        self.export_button.clicked.connect(self.export_selected)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_conversations)
        header.addWidget(self.import_button)
        header.addWidget(self.export_button)
        header.addWidget(self.refresh_button)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(10)

        side_title = QLabel("ARCHIVE")
        side_title.setObjectName("sectionLabel")
        side_layout.addWidget(side_title)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search all messages…")
        self.search_input.returnPressed.connect(self.search_archive)
        self.search_button = QPushButton("Search")
        self.search_button.clicked.connect(self.search_archive)
        self.semantic_search_button = QPushButton("Semantic")
        self.semantic_search_button.setToolTip("Search by meaning (requires the semantic extra)")
        self.semantic_search_button.clicked.connect(self.search_archive_semantic)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(self.search_button)
        search_row.addWidget(self.semantic_search_button)
        side_layout.addLayout(search_row)

        filter_row = QHBoxLayout()
        self.source_filter = QComboBox()
        self.category_filter = QComboBox()
        self.tag_filter = QComboBox()
        self.filter_button = QPushButton("Filter")
        self.filter_button.clicked.connect(self.apply_filters)
        filter_row.addWidget(self.source_filter, 1)
        filter_row.addWidget(self.category_filter, 1)
        filter_row.addWidget(self.tag_filter, 1)
        filter_row.addWidget(self.filter_button)
        side_layout.addLayout(filter_row)

        self.results_label = QLabel("Recent conversations")
        self.results_label.setObjectName("mutedLabel")
        side_layout.addWidget(self.results_label)

        self.conversation_list = QListWidget()
        self.conversation_list.setObjectName("conversationList")
        self.conversation_list.currentItemChanged.connect(self.open_selected_item)
        side_layout.addWidget(self.conversation_list, 1)

        self.load_more_button = QPushButton("Load more conversations")
        self.load_more_button.clicked.connect(self.load_more_conversations)
        self.load_more_button.setVisible(False)
        side_layout.addWidget(self.load_more_button)

        self.archive_count = QLabel("No conversations yet")
        self.archive_count.setObjectName("mutedLabel")
        side_layout.addWidget(self.archive_count)
        splitter.addWidget(sidebar)

        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(18, 12, 8, 8)
        detail_layout.setSpacing(10)

        self.conversation_title = QLabel("Select a conversation")
        self.conversation_title.setObjectName("conversationTitle")
        self.conversation_meta = QLabel(
            "Import a Claude or ChatGPT JSON export to get started."
        )
        self.conversation_meta.setObjectName("mutedLabel")
        detail_layout.addWidget(self.conversation_title)
        detail_layout.addWidget(self.conversation_meta)

        metadata_actions = QHBoxLayout()
        self.category_button = QPushButton("Set category")
        self.category_button.clicked.connect(self.edit_category)
        self.tags_button = QPushButton("Set tags")
        self.tags_button.clicked.connect(self.edit_tags)
        self.attach_button = QPushButton("Add file")
        self.attach_button.clicked.connect(self.attach_file)
        self.export_attachments_button = QPushButton("Export files")
        self.export_attachments_button.clicked.connect(self.export_selected_attachments)
        metadata_actions.addWidget(self.category_button)
        metadata_actions.addWidget(self.tags_button)
        metadata_actions.addWidget(self.attach_button)
        metadata_actions.addWidget(self.export_attachments_button)
        metadata_actions.addStretch(1)
        detail_layout.addLayout(metadata_actions)

        attachment_row = QHBoxLayout()
        self.attachment_list = QListWidget()
        self.attachment_list.setObjectName("attachmentList")
        self.attachment_list.setMaximumHeight(96)
        self.attachment_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.open_attachment_button = QPushButton("Open attachment")
        self.open_attachment_button.clicked.connect(self.open_selected_attachment)
        self.attachment_list.itemDoubleClicked.connect(
            lambda _item: self.open_selected_attachment()
        )
        attachment_row.addWidget(self.attachment_list, 1)
        attachment_row.addWidget(self.open_attachment_button)
        detail_layout.addLayout(attachment_row)

        self.message_view = QTextBrowser()
        self.message_view.setObjectName("messageView")
        self.message_view.setOpenExternalLinks(False)
        self.message_view.setPlaceholderText("Conversation messages will appear here.")
        detail_layout.addWidget(self.message_view, 1)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([350, 800])
        root.addWidget(splitter, 1)

        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage(f"Local database: {self.database}")

        menu = self.menuBar().addMenu("&File")
        import_action = QAction("Import archive…", self)
        import_action.triggered.connect(self.import_archive)
        menu.addAction(import_action)
        export_action = QAction("Export selected…", self)
        export_action.triggered.connect(self.export_selected)
        menu.addAction(export_action)
        menu.addSeparator()
        clear_action = QAction("Clear local archive…", self)
        clear_action.triggered.connect(self.clear_archive)
        menu.addAction(clear_action)
        menu.addSeparator()
        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.close)
        menu.addAction(exit_action)

        tools_menu = self.menuBar().addMenu("&Tools")
        self.ask_action = QAction("Ask your archive…", self)
        self.ask_action.setToolTip("Ask questions using local semantic retrieval and Ollama")
        self.ask_action.triggered.connect(self.ask_archive)
        tools_menu.addAction(self.ask_action)
        self.knowledge_action = QAction("Personal knowledge base…", self)
        self.knowledge_action.setToolTip("Curate and search decisions, tasks, projects, notes, ideas, and events")
        self.knowledge_action.triggered.connect(self.open_knowledge_manager)
        tools_menu.addAction(self.knowledge_action)

    def change_language(self, _index: int) -> None:
        language = self.language_selector.currentData()
        if language not in SUPPORTED_LANGUAGES:
            return
        self.language = language
        set_current_language(language)
        apply_translations(self, language)

    def open_knowledge_manager(self) -> None:
        dialog = KnowledgeManagerDialog(
            self.store, parent=self, source_conversation=self.current_selection
        )
        dialog.exec()

    def ask_archive(self) -> None:
        if self.ask_worker is not None and self.ask_worker.isRunning():
            return
        question, accepted = QInputDialog.getText(
            self, "Ask your archive", "Question (answered using local archive content):"
        )
        if not accepted or not question.strip():
            return
        self.ask_action.setEnabled(False)
        self.statusBar().showMessage("Searching archive and querying local Ollama…")
        self.ask_worker = ArchiveAskWorker(self.database, question.strip())
        self.ask_worker.completed.connect(self.show_archive_answer)
        self.ask_worker.failed.connect(self.show_archive_ask_error)
        self.ask_worker.finished.connect(self._archive_ask_finished)
        self.ask_worker.start()

    def show_archive_answer(self, answer: str) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(translate("ContextVault — Archive answer"))
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        answer_view = QTextBrowser(dialog)
        answer_view.setMarkdown(answer)
        layout.addWidget(answer_view, 1)
        close_button = QPushButton("Close", dialog)
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.exec()
        self.statusBar().showMessage(translate("Archive Q&A completed"), 5000)

    def show_archive_ask_error(self, error: str) -> None:
        QMessageBox.warning(
            self,
            translate("Archive Q&A failed"),
            f"Could not answer from the archive.\n\n{error}\n\n"
            + translate("Check that the semantic extra is installed and local Ollama is running."),
        )
        self.statusBar().showMessage(translate("Archive Q&A failed"), 5000)

    def _archive_ask_finished(self) -> None:
        self.ask_action.setEnabled(True)
        self.ask_worker = None

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #101820; color: #e8eef4; }
            QMenuBar, QMenu { background: #17232d; color: #e8eef4; }
            QMenuBar::item:selected, QMenu::item:selected { background: #263b4b; }
            QLabel#appTitle { font-size: 25px; font-weight: 700; color: #f4f8fb; }
            QLabel#subtitle, QLabel#mutedLabel { color: #94a8b8; }
            QLabel#sectionLabel { color: #7fa8c5; font-size: 11px; font-weight: 700; }
            QLabel#conversationTitle { font-size: 20px; font-weight: 650; }
            QWidget#sidebar { background: #15212b; border: 1px solid #263746; border-radius: 12px; }
            QLineEdit { background: #0e171e; border: 1px solid #354b5d; border-radius: 7px; padding: 9px; color: #f4f8fb; }
            QPushButton { background: #263b4b; border: 1px solid #3a5265; border-radius: 7px; padding: 9px 13px; color: #f2f6f9; }
            QPushButton:hover { background: #34536a; }
            QPushButton:disabled { color: #71818d; background: #202c35; }
            QPushButton#primaryButton { background: #176b87; border-color: #2585a4; font-weight: 650; }
            QPushButton#primaryButton:hover { background: #2183a2; }
            QListWidget { background: #0e171e; border: 1px solid #2a3d4c; border-radius: 8px; padding: 4px; outline: 0; }
            QListWidget::item { padding: 10px 8px; border-bottom: 1px solid #20303c; border-radius: 5px; }
            QListWidget::item:selected { background: #23465a; color: white; }
            QTextBrowser { background: #0e171e; border: 1px solid #2a3d4c; border-radius: 9px; padding: 12px; color: #e8eef4; }
            QStatusBar { color: #94a8b8; }
            QSplitter::handle { background: #101820; width: 8px; }
            """
        )

    @staticmethod
    def _populate_filter(combo: QComboBox, placeholder: str, values: list[str]) -> None:
        selected = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(placeholder, None)
        for value in values:
            combo.addItem(value, value)
        index = combo.findData(selected)
        if index >= 0:
            combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def apply_filters(self) -> None:
        self.search_input.clear()
        self.refresh_conversations()

    def _append_conversation_summaries(self, summaries: list) -> None:
        for summary in summaries:
            item = QListWidgetItem(
                f"{summary.title}\n{summary.source.upper()}  ·  "
                + translate("{count} messages").format(count=summary.message_count)
            )
            item.setData(
                Qt.ItemDataRole.UserRole, (summary.source, summary.external_id)
            )
            self.conversation_list.addItem(item)

    def _update_archive_count(self, total_conversations: int, total_messages: int) -> None:
        self.archive_count.setText(
            translate("{shown} shown · {total} total · {messages} messages").format(
                shown=f"{self.conversation_list.count():,}",
                total=f"{total_conversations:,}",
                messages=f"{total_messages:,}",
            )
        )

    def refresh_conversations(self) -> None:
        self.store = ArchiveStore(self.database)
        self._populate_filter(self.source_filter, "All sources", self.store.list_sources())
        self._populate_filter(self.category_filter, "All categories", self.store.list_categories())
        self._populate_filter(
            self.tag_filter, "All tags", [name for name, _count in self.store.list_tags()]
        )
        self.conversation_list.clear()
        self.conversation_offset = 0
        summaries = self.store.list_conversations(
            limit=self.conversation_page_size + 1,
            offset=0,
            source=self.source_filter.currentData(),
            category=self.category_filter.currentData(),
            tag=self.tag_filter.currentData(),
        )
        self.has_more_conversations = len(summaries) > self.conversation_page_size
        visible = summaries[: self.conversation_page_size]
        self._append_conversation_summaries(visible)
        self.conversation_offset = len(visible)
        self.load_more_button.setVisible(self.has_more_conversations)
        conversation_count, message_count = self.store.counts()
        self._update_archive_count(conversation_count, message_count)
        filtered = any(
            (
                self.source_filter.currentData(),
                self.category_filter.currentData(),
                self.tag_filter.currentData(),
            )
        )
        self.results_label.setText(
            "Filtered conversations" if filtered else "Recent conversations"
        )
        self.statusBar().showMessage(f"Archive loaded · {self.database}")
        apply_translations(self, self.language)

    def load_more_conversations(self) -> None:
        if self.search_input.text().strip():
            return
        summaries = self.store.list_conversations(
            limit=self.conversation_page_size + 1,
            offset=self.conversation_offset,
            source=self.source_filter.currentData(),
            category=self.category_filter.currentData(),
            tag=self.tag_filter.currentData(),
        )
        self.has_more_conversations = len(summaries) > self.conversation_page_size
        visible = summaries[: self.conversation_page_size]
        self._append_conversation_summaries(visible)
        self.conversation_offset += len(visible)
        self.load_more_button.setVisible(self.has_more_conversations)
        conversation_count, message_count = self.store.counts()
        self._update_archive_count(conversation_count, message_count)
        self.statusBar().showMessage(
            f"Loaded {self.conversation_list.count():,} conversations"
        )

    def _update_conversation_metadata(self) -> None:
        if self.current_database_id is None:
            return
        found = self.store.get_conversation(self.current_database_id)
        if found is None:
            return
        summary, _messages = found
        tags = self.store.get_tags(self.current_database_id)
        details = [
            summary.source.upper(),
            translate("{count} messages").format(count=summary.message_count),
        ]
        if summary.created_at:
            details.append(summary.created_at)
        if summary.category:
            details.append(translate("Category: {category}").format(category=summary.category))
        if tags:
            details.append(translate("Tags: ") + ", ".join(tags))
        self.conversation_meta.setText("  ·  ".join(details))

    def edit_category(self) -> None:
        if self.current_database_id is None:
            return
        found = self.store.get_conversation(self.current_database_id)
        if found is None:
            return
        summary, _messages = found
        category, accepted = QInputDialog.getText(
            self,
            "Conversation category",
            "Category (leave blank to clear):",
            text=summary.category or "",
        )
        if accepted:
            self.store.set_category(self.current_database_id, category or None)
            self._update_conversation_metadata()
            self.refresh_conversations()

    def edit_tags(self) -> None:
        if self.current_database_id is None:
            return
        tags = ", ".join(self.store.get_tags(self.current_database_id))
        value, accepted = QInputDialog.getText(
            self,
            "Conversation tags",
            "Comma-separated tags (blank to clear):",
            text=tags,
        )
        if accepted:
            self.store.set_tags(
                self.current_database_id,
                [tag.strip() for tag in value.split(",") if tag.strip()],
            )
            self._update_conversation_metadata()
            self.refresh_conversations()

    def attach_file(self) -> None:
        if self.current_selection is None:
            QMessageBox.information(
                self, translate("No conversation selected"), translate("Select a conversation first.")
            )
            return
        found = self.store.get_conversation_by_external_id(*self.current_selection)
        if found is None:
            QMessageBox.warning(
                self, translate("Conversation unavailable"), translate("Refresh the archive and try again.")
            )
            return
        summary, messages = found
        if not messages:
            QMessageBox.information(
                self, translate("No messages"), translate("This conversation has no messages to attach a file to.")
            )
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, translate("Add file to selected conversation"), str(Path.home()), translate("All files (*)")
        )
        if not filename:
            return
        selected_reference: str | None = None
        references = self.store.list_attachment_references(
            summary.source, summary.external_id
        )
        if references:
            options = [
                f"Message {item.message_ordinal} · {item.display_name} · {item.status}"
                for item in references
            ]
            selected, accepted = QInputDialog.getItem(
                self, translate("Link file to reference"), translate("Select the exact export reference:"),
                options, 0, False,
            )
            if not accepted:
                return
            selected_index = options.index(selected)
            selected_reference = references[selected_index].reference_value
            ordinal = references[selected_index].message_ordinal
        else:
            ordinal, accepted = QInputDialog.getInt(
                self,
                translate("Choose message"),
                f"Zero-based message position (0–{len(messages) - 1}):",
                value=0,
                minValue=0,
                maxValue=len(messages) - 1,
            )
            if not accepted:
                return
        try:
            if selected_reference is not None:
                added = self.store.link_attachment_to_reference(
                    Path(filename), summary.source, summary.external_id,
                    ordinal, selected_reference,
                )
            else:
                added = self.store.add_attachment(
                    Path(filename), summary.source, summary.external_id, ordinal
                )
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Could not store attachment"), str(exc))
            return
        if not added:
            QMessageBox.information(
                self, translate("Duplicate file"), translate("This file is already attached to that message.")
            )
        else:
            self.statusBar().showMessage(
                translate("Stored attachment: {filename}").format(filename=Path(filename).name)
            )
        self.open_selected_item(self.conversation_list.currentItem(), None)

    def export_selected_attachments(self) -> None:
        if self.current_selection is None:
            QMessageBox.information(
                self, translate("No conversation selected"), translate("Select a conversation first.")
            )
            return
        folder = QFileDialog.getExistingDirectory(
            self, translate("Choose attachment export folder"), str(Path.home())
        )
        if not folder:
            return
        try:
            files = self.store.export_attachments(
                Path(folder),
                source=self.current_selection[0],
                external_id=self.current_selection[1],
            )
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Attachment export failed"), str(exc))
            return
        if not files:
            QMessageBox.information(
                self, translate("No stored files"), translate("This conversation has no stored binary attachments.")
            )
            return
        self.statusBar().showMessage(
            translate("Exported {count} unique file(s) to {folder}").format(
                count=len(files), folder=folder
            )
        )

    def clear_archive(self) -> None:
        """Ask for explicit confirmation before deleting the local archive contents."""
        if self.import_worker is not None and self.import_worker.isRunning():
            QMessageBox.warning(self, translate("Import in progress"), translate("Wait for the current import to finish before clearing the archive."))
            return
        if self.ask_worker is not None and self.ask_worker.isRunning():
            QMessageBox.warning(self, translate("Archive Q&A in progress"), translate("Wait for the archive question to finish before clearing the archive."))
            return
        confirmation = QMessageBox.question(
            self, translate("Clear local archive"),
            translate("This permanently deletes all imported conversations, categories, tags, and stored attachments from the local archive.\n\nThis cannot be undone. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.clear_archive()
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            QMessageBox.critical(self, translate("Archive clear failed"), str(exc))
            return
        self.current_selection = None
        self.current_database_id = None
        self.current_conversation = None
        self.conversation_title.setText("Select a conversation")
        self.conversation_meta.setText("Archive cleared.")
        self.message_view.clear()
        self.refresh_conversations()
        QMessageBox.information(self, translate("Archive cleared"), translate("The local archive has been cleared."))

    def import_archive(self) -> None:
        if self.import_worker is not None and self.import_worker.isRunning():
            return
        filename, _ = QFileDialog.getOpenFileName(
            self,
            translate("Import AI conversation archive"),
            str(Path.home()),
            translate("JSON archives (*.json);;All files (*)"),
        )
        if not filename:
            return
        self.import_button.setEnabled(False)
        self.statusBar().showMessage("Importing and indexing archive…")
        self.import_worker = ImportWorker(Path(filename), self.database)
        self.import_worker.completed.connect(self._import_completed)
        self.import_worker.failed.connect(self._import_failed)
        self.import_worker.finished.connect(self._import_thread_finished)
        self.import_worker.start()

    def _import_completed(
        self, added: int, updated: int, unchanged: int, total: int, message_summary: str
    ) -> None:
        self.refresh_conversations()
        QMessageBox.information(
            self,
            translate("Import complete"),
            f"New: {added:,}  ·  Updated: {updated:,}  ·  Unchanged: {unchanged:,}\n"
            f"Archive now contains {total:,} conversations and {message_summary}.",
        )

    def _import_failed(self, error: str) -> None:
        QMessageBox.critical(self, translate("Import failed"), error)
        self.statusBar().showMessage(translate("Import failed."))

    def _import_thread_finished(self) -> None:
        self.import_button.setEnabled(True)
        self.import_worker = None

    def search_archive(self) -> None:
        query = self.search_input.text().strip()
        if not query:
            self.refresh_conversations()
            return
        try:
            results = self.store.search(query, limit=200)
        except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Search error"), str(exc))
            return
        self.load_more_button.setVisible(False)
        self.conversation_list.clear()
        for result in results:
            item = QListWidgetItem(
                f"{result.title}\n{result.source.upper()} · {result.role}\n"
                f"{' '.join(result.content.split())[:150]}"
            )
            item.setData(
                Qt.ItemDataRole.UserRole,
                (result.source, result.conversation_id),
            )
            self.conversation_list.addItem(item)
        self.results_label.setText(
            translate("Search results · {count} matches").format(count=len(results))
        )
        self.statusBar().showMessage(
            translate("{count} matching messages").format(count=len(results))
        )

    def search_archive_semantic(self) -> None:
        query = self.search_input.text().strip()
        if not query:
            self.refresh_conversations()
            return
        try:
            from contextvault.semantic import semantic_search

            results = semantic_search(self.database, query, limit=200)
        except ImportError:
            QMessageBox.warning(
                self, translate("Semantic search unavailable"),
                translate("Install the optional dependencies with: uv sync --extra desktop --extra semantic"),
            )
            return
        except (OSError, ValueError, TypeError, RuntimeError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Semantic search error"), str(exc))
            return
        self.load_more_button.setVisible(False)
        self.conversation_list.clear()
        for result in results:
            item = QListWidgetItem(
                f"{result.title}\n{result.source.upper()} · {result.role} · semantic\\n"
                f"{' '.join(result.content.split())[:150]}"
            )
            item.setData(Qt.ItemDataRole.UserRole, (result.source, result.conversation_id))
            self.conversation_list.addItem(item)
        self.results_label.setText(
            translate("Semantic results · {count} matches").format(count=len(results))
        )
        self.statusBar().showMessage(
            translate("{count} semantically related messages").format(count=len(results))
        )

    def open_selected_item(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            return
        selection = current.data(Qt.ItemDataRole.UserRole)
        if not selection:
            return
        source, external_id = selection
        try:
            found = self.store.get_conversation_by_external_id(source, external_id)
        except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Could not open conversation"), str(exc))
            return
        if found is None:
            self.statusBar().showMessage(translate("Conversation no longer exists in the archive."))
            return
        summary, messages = found
        self.current_selection = (source, external_id)
        self.current_database_id = summary.database_id
        self.current_conversation = Conversation(
            conversation_id=summary.external_id,
            title=summary.title,
            source=summary.source,
            created_at=summary.created_at,
            updated_at=summary.updated_at,
            messages=[
                Message(
                    role=message.role,
                    content=message.content,
                    created_at=message.created_at,
                    attachments=message.attachments,
                )
                for message in messages
            ],
        )
        self.conversation_title.setText(summary.title)
        self._update_conversation_metadata()
        stored_attachments: dict[int, list[str]] = {}
        for attachment in self.store.list_attachments(source, external_id):
            stored_attachments.setdefault(attachment.message_ordinal, []).append(
                f"{attachment.original_name} ({attachment.size_bytes:,} bytes)"
            )
        blocks: list[str] = []
        for ordinal, message in enumerate(messages):
            role = html.escape(message.role)
            paragraphs = message.content.splitlines() or [message.content]
            rendered_paragraphs = [
                _render_message_paragraph(paragraph) for paragraph in paragraphs
            ]
            body = "".join(rendered_paragraphs)
            reference_names = [str(name) for name in message.attachments]
            stored_names = stored_attachments.get(ordinal, [])
            attachment_sections: list[str] = []
            if reference_names:
                names = ", ".join(html.escape(name) for name in reference_names)
                attachment_sections.append(
                    f"<p><i>Export references (original file not embedded): {names}</i></p>"
                )
            if stored_names:
                names = ", ".join(html.escape(name) for name in stored_names)
                attachment_sections.append(f"<p><i>Stored in archive: {names}</i></p>")
            attachments = "".join(attachment_sections)
            timestamp = f"<small>{html.escape(message.created_at)}</small>" if message.created_at else ""
            blocks.append(
                f'<section style="margin:12px 0;padding:12px;border:1px solid #354b5d;'
                f'border-radius:8px"><b>{role}</b> {timestamp}{body}{attachments}</section>'
            )
        self.message_view.setHtml(
            "<html><body style='font-family:Segoe UI,sans-serif;line-height:1.55'>"
            + "".join(blocks)
            + "</body></html>"
        )
        _apply_message_block_directions(self.message_view.document())
        self.attachment_list.clear()
        attachments = self.store.list_attachments(source, external_id)
        for attachment in attachments:
            item = QListWidgetItem(
                f"Message {attachment.message_ordinal} · {attachment.original_name} · "
                f"{attachment.size_bytes:,} bytes · {attachment.mime_type}"
            )
            item.setData(Qt.ItemDataRole.UserRole, attachment)
            self.attachment_list.addItem(item)
        self.open_attachment_button.setEnabled(bool(attachments))

    def open_selected_attachment(self) -> None:
        item = self.attachment_list.currentItem()
        if item is None:
            QMessageBox.information(
                self, translate("No attachment selected"), translate("Select a stored attachment first.")
            )
            return
        attachment = item.data(Qt.ItemDataRole.UserRole)
        try:
            content = self.store.get_attachment_content(attachment.sha256)
            suffix = Path(attachment.original_name).suffix.lower()
            if len(suffix) > 12 or not suffix[1:].isalnum():
                suffix = ".bin"
            target = Path(self._attachment_tempdir.name) / f"{attachment.sha256}{suffix}"
            if not target.exists():
                target.write_bytes(content)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
                QMessageBox.warning(
                    self, translate("Could not open attachment"),
                    translate("Windows could not find an application associated with this file type. ")
                    + translate("Use Export files to save it to a chosen folder."),
                )
                return
            self.statusBar().showMessage(f"Opened attachment: {attachment.original_name}")
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            QMessageBox.warning(self, translate("Attachment open failed"), str(exc))

    def export_selected(self) -> None:
        conversation = self.current_conversation
        if conversation is None:
            QMessageBox.information(self, "Nothing selected", translate("Select a conversation first."))
            return
        choice = QMessageBox(self)
        choice.setWindowTitle(translate("Export conversation"))
        choice.setText(translate("Choose an export format."))
        markdown_button = choice.addButton(translate("Markdown"), QMessageBox.ButtonRole.AcceptRole)
        html_button = choice.addButton(translate("HTML"), QMessageBox.ButtonRole.AcceptRole)
        json_button = choice.addButton(translate("JSON"), QMessageBox.ButtonRole.AcceptRole)
        choice.addButton(QMessageBox.StandardButton.Cancel)
        choice.exec()
        clicked = choice.clickedButton()
        if clicked is markdown_button:
            folder = QFileDialog.getExistingDirectory(self, translate("Choose Markdown export folder"))
            if folder:
                export_markdown([conversation], Path(folder))
                self.statusBar().showMessage(f"Markdown exported to {folder}")
        elif clicked is html_button:
            folder = QFileDialog.getExistingDirectory(self, translate("Choose HTML export folder"))
            if folder:
                export_html([conversation], Path(folder))
                self.statusBar().showMessage(f"HTML exported to {folder}")
        elif clicked is json_button:
            filename, _ = QFileDialog.getSaveFileName(
                self, translate("Save JSON archive"), f"{conversation.title}.json", translate("JSON (*.json)")
            )
            if filename:
                export_json([conversation], Path(filename))
                self.statusBar().showMessage(f"JSON exported to {filename}")


def main() -> int:
    """Launch the ContextVault desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("ContextVault")
    app.setFont(QFont("Segoe UI", 10))
    window = ContextVaultWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
