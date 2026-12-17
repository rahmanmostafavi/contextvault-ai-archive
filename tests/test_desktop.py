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

    window = ContextVaultWindow(database)
    assert window.conversation_list.count() == 1
    assert "1 conversations" in window.archive_count.text()
    window.conversation_list.setCurrentRow(0)
    assert window.conversation_title.text() == "Desktop smoke test"
    assert "Window is connected." in window.message_view.toPlainText()
    window.close()
    application.processEvents()
