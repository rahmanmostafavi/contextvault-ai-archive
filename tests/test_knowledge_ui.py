import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from contextvault.i18n import set_current_language
from contextvault.knowledge_ui import KnowledgeEntryEditor, KnowledgeManagerDialog
from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def test_knowledge_manager_searches_entries_and_links_selected_conversation(
    tmp_path: Path,
) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    database = tmp_path / "knowledge-ui.sqlite3"
    store = ArchiveStore(database)
    store.import_conversations(
        [
            Conversation(
                conversation_id="knowledge-source-1",
                title="Local-first architecture",
                source="chatgpt",
                messages=[
                    Message(role="assistant", content="Keep all user data on the local machine.")
                ],
            )
        ]
    )
    entry_id = store.create_knowledge_entry(
        "decision",
        "Keep data local",
        "The application stores personal knowledge in a local SQLite database.",
    )

    dialog = KnowledgeManagerDialog(
        store, source_conversation=("chatgpt", "knowledge-source-1")
    )
    dialog.refresh_entries(select_id=entry_id)

    assert dialog.entry_list.count() == 1
    assert dialog.detail_title.text() == "Keep data local"
    assert "local SQLite database" in dialog.detail_view.toPlainText()

    dialog.link_current_conversation()
    sources = store.list_knowledge_sources(entry_id)
    assert len(sources) == 1
    assert sources[0].conversation_title == "Local-first architecture"
    assert sources[0].status == "available"

    dialog.search_input.setText("SQLite")
    dialog.refresh_entries()
    assert dialog.entry_list.count() == 1
    dialog.search_input.setText("nonexistent phrase")
    dialog.refresh_entries()
    assert dialog.entry_list.count() == 0

    dialog.close()
    application.processEvents()


def test_knowledge_dialogs_follow_persisted_language_and_rtl(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    set_current_language("fa")
    dialog = KnowledgeManagerDialog(ArchiveStore(tmp_path / "knowledge-fa.sqlite3"))

    assert dialog.windowTitle() == "ContextVault — دانش شخصی"
    assert dialog.add_button.text() == "افزودن"
    assert dialog.search_input.placeholderText() == "جست‌وجو در دانش شخصی…"
    assert application.layoutDirection().name == "RightToLeft"

    editor = KnowledgeEntryEditor(dialog)
    assert editor.windowTitle() == "افزودن مورد دانش"
    assert editor.kind_input.currentText() == "تصمیم"
    assert any(
        button.text() == "ذخیره"
        for button in editor.findChildren(QPushButton)
    )

    editor.close()
    dialog.close()
    set_current_language("en")
    application.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    application.processEvents()



def test_knowledge_manager_can_unlink_source_without_deleting_knowledge(
    tmp_path: Path, monkeypatch,
) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    store = ArchiveStore(tmp_path / "knowledge-unlink.sqlite3")
    store.import_conversations(
        [
            Conversation(
                conversation_id="unlink-source-1",
                title="Source conversation",
                source="chatgpt",
                messages=[Message(role="assistant", content="Keep the data local.")],
            )
        ]
    )
    entry_id = store.create_knowledge_entry(
        "decision", "Local data", "Store all data locally.",
        sources=[("chatgpt", "unlink-source-1", 0)],
    )
    dialog = KnowledgeManagerDialog(store)
    dialog.refresh_entries(select_id=entry_id)
    assert dialog.source_list.count() == 1
    source_item = dialog.source_list.item(0)
    dialog.source_list.setCurrentItem(source_item)
    monkeypatch.setattr(
        "contextvault.knowledge_ui.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )

    dialog.unlink_selected_source()

    assert store.get_knowledge_entry(entry_id) is not None
    assert store.list_knowledge_sources(entry_id) == []
    assert dialog.source_list.count() == 0
    assert store.verify() == []
    dialog.close()
    application.processEvents()
