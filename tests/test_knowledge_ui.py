import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from contextvault.knowledge_ui import KnowledgeManagerDialog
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
