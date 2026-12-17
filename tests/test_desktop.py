import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from contextvault.desktop import ContextVaultWindow
from contextvault.models import Conversation, Message
from contextvault.storage import ArchiveStore


def test_desktop_window_loads_local_archive(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    database = tmp_path / "desktop.sqlite3"
    ArchiveStore(database).import_conversations(
        [
            Conversation(
                conversation_id="desktop-1",
                title="Desktop smoke test",
                source="chatgpt",
                messages=[Message(role="assistant", content="Window is connected.")],
            )
        ]
    )

    store = ArchiveStore(database)
    summary = store.list_conversations()[0]
    store.set_category(summary.database_id, "Development")
    store.set_tags(summary.database_id, ["Python"])

    window = ContextVaultWindow(database)
    assert window.conversation_list.count() == 1
    assert "1 shown" in window.archive_count.text()
    assert window.category_filter.findData("Development") >= 0
    assert window.tag_filter.findData("Python") >= 0
    window.category_filter.setCurrentIndex(window.category_filter.findData("Development"))
    window.apply_filters()
    assert window.conversation_list.count() == 1
    window.conversation_list.setCurrentRow(0)
    assert window.conversation_title.text() == "Desktop smoke test"
    assert "Category: Development" in window.conversation_meta.text()
    assert "Tags: Python" in window.conversation_meta.text()
    assert "Window is connected." in window.message_view.toPlainText()
    window.close()
    application.processEvents()
