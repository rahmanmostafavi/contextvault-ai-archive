import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QVBoxLayout, QWidget

from contextvault.i18n import (
    LANGUAGE_NAMES,
    SUPPORTED_LANGUAGES,
    apply_translations,
    translate,
)


def _application() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_all_supported_languages_have_names_and_safe_fallback() -> None:
    assert set(LANGUAGE_NAMES) == set(SUPPORTED_LANGUAGES)
    for language in SUPPORTED_LANGUAGES:
        assert translate("Import archive", language)
        assert translate("A not-yet-translated source string", language) == (
            "A not-yet-translated source string"
        )


def test_widget_translation_is_reversible_and_persian_sets_rtl() -> None:
    app = _application()
    root = QWidget()
    layout = QVBoxLayout(root)
    label = QLabel("Import archive")
    search = QLineEdit()
    search.setText("Search")
    search.setPlaceholderText("Search all messages…")
    values = QComboBox()
    values.addItem("Decision", "decision")
    selector = QComboBox()
    selector.setObjectName("languageSelector")
    selector.addItem("English", "en")
    layout.addWidget(label)
    layout.addWidget(search)
    layout.addWidget(values)
    layout.addWidget(selector)

    apply_translations(root, "fa")
    assert label.text() == "درون‌ریزی آرشیو"
    assert search.placeholderText() == "جست‌وجو در همه پیام‌ها…"
    assert search.text() == "Search"
    assert values.currentText() == "تصمیم"
    assert values.currentData() == "decision"
    assert selector.currentText() == "English"
    assert app.layoutDirection() == Qt.LayoutDirection.RightToLeft

    label.setText("Recent conversations")
    apply_translations(root, "fa")
    assert label.text() == "مکالمات اخیر"

    apply_translations(root, "en")
    assert label.text() == "Recent conversations"
    assert search.placeholderText() == "Search all messages…"
    assert values.currentText() == "Decision"
    assert app.layoutDirection() == Qt.LayoutDirection.LeftToRight
