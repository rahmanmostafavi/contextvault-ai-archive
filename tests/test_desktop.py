import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from contextvault.desktop import ContextVaultWindow, _render_message_paragraph
from contextvault.i18n import set_current_language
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
    assert window.ask_action.text() == "Ask your archive…"
    assert window.ask_action.isEnabled()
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


def test_desktop_language_selector_switches_translation_and_direction(
    tmp_path: Path,
) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    set_current_language("en")
    window = ContextVaultWindow(tmp_path / "language.sqlite3")

    assert window.language_selector.count() == 7
    assert window.import_button.text() == "Import archive"

    window.language_selector.setCurrentIndex(window.language_selector.findData("fa"))
    assert window.import_button.text() == "درون‌ریزی آرشیو"
    assert window.windowTitle() == "ContextVault — آرشیو مکالمات هوش مصنوعی"
    assert application.layoutDirection().name == "RightToLeft"

    window.language_selector.setCurrentIndex(window.language_selector.findData("ja"))
    assert window.import_button.text() == "アーカイブをインポート"
    assert application.layoutDirection().name == "LeftToRight"

    window.language_selector.setCurrentIndex(window.language_selector.findData("en"))
    assert window.import_button.text() == "Import archive"
    window.close()
    application.processEvents()


def test_mixed_persian_english_message_keeps_rtl_rendering_when_ui_language_changes(
    tmp_path: Path,
) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    set_current_language("en")
    database = tmp_path / "mixed-rtl.sqlite3"
    mixed_text = "سلام ChatGPT — train 2112: OK"
    ArchiveStore(database).import_conversations(
        [
            Conversation(
                conversation_id="mixed-rtl-1",
                title="Mixed RTL/LTR",
                source="chatgpt",
                messages=[Message(role="user", content=mixed_text)],
            )
        ]
    )

    window = ContextVaultWindow(database)
    window.conversation_list.setCurrentRow(0)
    paragraph_html = _render_message_paragraph(mixed_text)
    assert 'dir="rtl"' in paragraph_html
    assert "unicode-bidi:plaintext" in paragraph_html
    assert mixed_text in window.message_view.toPlainText()
    matching_blocks = []
    block = window.message_view.document().begin()
    while block.isValid():
        if mixed_text in block.text():
            matching_blocks.append(block)
        block = block.next()
    assert len(matching_blocks) == 1
    assert matching_blocks[0].blockFormat().layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert matching_blocks[0].blockFormat().alignment() == Qt.AlignmentFlag.AlignRight

    window.language_selector.setCurrentIndex(window.language_selector.findData("fa"))
    assert mixed_text in window.message_view.toPlainText()
    block = window.message_view.document().begin()
    while block.isValid() and mixed_text not in block.text():
        block = block.next()
    assert block.isValid()
    assert block.blockFormat().layoutDirection() == Qt.LayoutDirection.RightToLeft

    window.language_selector.setCurrentIndex(window.language_selector.findData("en"))
    window.close()
    application.processEvents()


def test_desktop_displays_stored_binary_attachments(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    database = tmp_path / "desktop-attachments.sqlite3"
    store = ArchiveStore(database)
    store.import_conversations(
        [
            Conversation(
                conversation_id="desktop-attachment",
                title="Attachment browser",
                source="claude",
                messages=[
                    Message(
                        role="user",
                        content="See the attached report.",
                        attachments=["report.pdf", "file_uuid:claude-file-123"],
                    )
                ],
            )
        ]
    )
    source_file = tmp_path / "report.txt"
    source_file.write_text("stored content", encoding="utf-8")
    store.add_attachment(source_file, "claude", "desktop-attachment", 0)

    window = ContextVaultWindow(database)
    window.conversation_list.setCurrentRow(0)

    assert window.attach_button.text() == "Add file"
    assert window.export_attachments_button.text() == "Export files"
    assert "report.txt (14 bytes)" in window.message_view.toPlainText()
    rendered = window.message_view.toPlainText()
    assert "Export references (original file not embedded)" in rendered
    assert "report.pdf" in rendered
    assert "file_uuid:claude-file-123" in rendered
    assert "Stored in archive: report.txt (14 bytes)" in rendered
    window.close()
    application.processEvents()


def test_desktop_loads_conversations_in_pages(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    application = QApplication.instance() or QApplication([])
    database = tmp_path / "desktop-pagination.sqlite3"
    ArchiveStore(database).import_conversations(
        [
            Conversation(
                conversation_id=f"conversation-{index}",
                title=f"Conversation {index}",
                source="chatgpt",
                messages=[Message(role="user", content=f"Message {index}")],
            )
            for index in range(105)
        ]
    )

    window = ContextVaultWindow(database)
    assert window.conversation_list.count() == 100
    assert not window.load_more_button.isHidden()
    window.load_more_button.click()
    assert window.conversation_list.count() == 105
    assert window.load_more_button.isHidden()
    assert "105 shown" in window.archive_count.text()
    window.close()
    application.processEvents()
