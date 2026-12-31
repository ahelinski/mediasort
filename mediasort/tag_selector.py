"""Reusable tag input/selector.

In the default multi-select mode (used by the Browse panel) the widget owns
the tag entry field (with suggestions provided by the shared
:class:`TagSuggestionBox`), the list of selected tags with per-tag remove
buttons, the "clear all" action and the OR/AND matching mode.

In ``input_only`` mode (used by the File Info Panel) only the entry field
and its suggestion popup are shown.  No selected-tags list, clear-all button
or OR/AND controls are part of that layout; Enter and suggestion handling
are left to the caller, and clicking a suggestion just fills the field.
"""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QRadioButton, QVBoxLayout,
    QWidget,
)

from .i18n import tr
from .tag_hierarchy import path_key
from .tag_suggestions import TagSuggestionBox
from .tags_db import MAX_TAG_LENGTH
from . import styles


class TagSelectorComponent(QWidget):
    """Field + selected tags + remove/clear + OR/AND combination mode."""

    changed = Signal()

    def __init__(self, tags_db, parent=None, show_match_mode=True,
                 input_only=False):
        super().__init__(parent)
        self.tags_db = tags_db
        self._selected = []
        self._input_only = bool(input_only)
        self._show_match_mode = bool(show_match_mode) and not self._input_only
        self._build_ui()
        self._suggestions = TagSuggestionBox(
            self.window(), self.line_edit, self._available_tag_names
        )
        self._suggestions.suggestionAccepted.connect(
            self._accept_suggestion
        )
        # In input-only mode the caller owns Enter (Tag / Timestamp actions).
        if not self._input_only:
            self.line_edit.returnPressed.connect(self._accept_typed)
        self._refresh_selected()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.line_edit = QLineEdit(self)
        self.line_edit.setMaxLength(MAX_TAG_LENGTH)
        self.line_edit.setPlaceholderText(
            tr("browse_panel.tag_entry_placeholder")
        )
        layout.addWidget(self.line_edit)

        self.selected_list = QListWidget(self)
        self.selected_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.selected_list.setFocusPolicy(Qt.NoFocus)
        self.selected_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.selected_list.setMinimumHeight(64)
        self.selected_list.setMaximumHeight(150)
        if self._input_only:
            self.selected_list.hide()
        else:
            layout.addWidget(self.selected_list)

        self.clear_btn = QPushButton(tr("browse_panel.clear_tags"), self)
        self.clear_btn.clicked.connect(self.clear)
        if self._input_only:
            self.clear_btn.hide()
        else:
            layout.addWidget(self.clear_btn, 0, Qt.AlignLeft)

        self.match_widget = QWidget(self)
        match_layout = QHBoxLayout(self.match_widget)
        match_layout.setContentsMargins(0, 0, 0, 0)
        match_layout.setSpacing(10)
        self.any_radio = QRadioButton(
            tr("browse_panel.tag.any_match"), self.match_widget
        )
        self.any_radio.setToolTip(tr("browse_dialog.tag_combine_or_tooltip"))
        self.all_radio = QRadioButton(
            tr("browse_panel.tag.all_match"), self.match_widget
        )
        self.all_radio.setToolTip(tr("browse_dialog.tag_combine_and_tooltip"))
        self.match_group = QButtonGroup(self)
        self.match_group.setExclusive(True)
        self.match_group.addButton(self.any_radio)
        self.match_group.addButton(self.all_radio)
        self.any_radio.setChecked(True)
        self.any_radio.toggled.connect(self._on_match_toggled)
        self.all_radio.toggled.connect(self._on_match_toggled)
        match_layout.addWidget(self.any_radio)
        match_layout.addWidget(self.all_radio)
        match_layout.addStretch(1)
        layout.addWidget(self.match_widget)
        self.match_widget.setVisible(bool(self._show_match_mode))

    # ------------------------------------------------------------------
    # Selection queries
    # ------------------------------------------------------------------
    def tags(self):
        return list(self._selected)

    def match_mode(self):
        return "and" if self.all_radio.isChecked() else "or"

    def set_match_mode(self, mode):
        if mode not in ("or", "and"):
            return
        if mode == "and":
            self.all_radio.setChecked(True)
        else:
            self.any_radio.setChecked(True)

    def focus_input(self, select_all=False):
        self.line_edit.setFocus(Qt.OtherFocusReason)
        if select_all:
            self.line_edit.selectAll()

    def clear_input(self):
        """Clear the entry field and hide its suggestion popup."""
        self.line_edit.clear()
        self._suggestions.hide()

    def _available_tag_names(self):
        return self.tags_db.tag_paths()

    def _canonical_tag(self, text):
        """Resolve typed text to the database's spelling, or None."""
        name = self.tags_db.normalize_tag(text)
        if not name:
            return None
        key = path_key(name)
        for known in self.tags_db.tag_paths():
            if path_key(known) == key:
                return known
        return None

    # ------------------------------------------------------------------
    # Adding / removing
    # ------------------------------------------------------------------
    def add_tag(self, name):
        canonical = self._canonical_tag(name)
        if canonical is None:
            return False
        return self._add_canonical(canonical)

    def _add_canonical(self, name):
        key = path_key(name)
        if any(path_key(selected) == key for selected in self._selected):
            return False
        self._selected.append(name)
        self._refresh_selected()
        self.changed.emit()
        return True

    def _accept_typed(self):
        canonical = self._canonical_tag(self.line_edit.text())
        if canonical is None:
            # Keep the text so the user can correct it or pick a suggestion.
            return
        self._add_canonical(canonical)
        self._suggestions.hide()
        self.line_edit.clear()
        self.focus_input()

    def _accept_suggestion(self, name):
        if self._input_only:
            # No selection list here: a suggestion only fills the field so
            # the caller's Enter / button action can use it.
            self.line_edit.setText(name)
            self.line_edit.setCursorPosition(len(name))
            self._suggestions.hide()
            self.focus_input()
            return
        canonical = self._canonical_tag(name)
        if canonical is None:
            return
        self._add_canonical(canonical)
        self.line_edit.clear()
        self.focus_input()

    def remove_tag(self, name):
        key = path_key(name)
        for index, selected in enumerate(self._selected):
            if path_key(selected) == key:
                del self._selected[index]
                self._refresh_selected()
                self.changed.emit()
                return True
        return False

    def clear(self):
        if not self._selected:
            return
        self._selected = []
        self._refresh_selected()
        self.changed.emit()

    # ------------------------------------------------------------------
    # List / combination mode rendering
    # ------------------------------------------------------------------
    def _refresh_selected(self):
        self.selected_list.clear()
        for name in self._selected:
            row = QWidget(self.selected_list)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(6, 2, 6, 2)
            row_layout.setSpacing(8)

            label = QLabel(name, row)
            label.setStyleSheet(styles.FILE_TAG_ROW)
            label.setToolTip(name)
            row_layout.addWidget(label)
            row_layout.addStretch(1)

            remove_btn = QPushButton("\u00d7", row)
            remove_btn.setFlat(True)
            remove_btn.setCursor(Qt.PointingHandCursor)
            remove_btn.setStyleSheet(styles.REMOVE_ICON)
            remove_btn.setToolTip(tr("browse_panel.remove_tag_tooltip"))
            remove_btn.clicked.connect(
                lambda _checked=False, n=name: self.remove_tag(n)
            )
            row_layout.addWidget(remove_btn)

            item = QListWidgetItem()
            item.setSizeHint(QSize(0, row.sizeHint().height()))
            self.selected_list.addItem(item)
            self.selected_list.setItemWidget(item, row)
        self.clear_btn.setEnabled(bool(self._selected))

    def _on_match_toggled(self, checked):
        if checked:
            self.changed.emit()
