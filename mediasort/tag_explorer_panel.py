"""Non-modal Tag Explorer panel (default key E).

The panel is anchored to the left edge of the screen, in the same place as
the Browse panel; showing one hides the other.  It has one section:

* three mode buttons - Recent / Popular / Alphabetical - switched with
  plain Left / Right while the list (or a mode button) has focus, without
  wrapping just like the folder selector's tabs;
* a Filter field using the shared TagSelectorComponent in input-only mode:
  the typed text only filters the list (case-insensitive substring) and is
  never added to a tag selection; the field's autocomplete merely fills the
  text;
* a tag list.  Each row shows the tag path, its occurrence count (every
  timestamp entry counts separately), a pencil to edit the tag and a
  magnifier to show its next occurrence through MainWindow.
* tag-preview filters at the bottom (skip images / skip videos / skip
  entries scored below a threshold).  They affect only the files selected
  by the magnifier and its tag-browse sequence; the tag list and its counts
  never change.

Recent orders by the latest assignment in the tag's subtree, Popular by
the number of occurrences in the subtree (timestamps included as separate
occurrences), Alphabetical case-insensitively.  The list covers stored tags
and their virtual ancestors, matching the branching-tag model used
elsewhere.  The magnifier preview always orders its files by their highest
score for the tag, from highest to lowest.
"""
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSizePolicy, QSpinBox, QTextEdit, QVBoxLayout, QWidget,
)

from . import icons, styles
from .i18n import tr, tr_plural
from .key_utils import matches_any
from .tag_edit_dialog import TagEditDialog
from .tag_selector import TagSelectorComponent

TAG_EXPLORER_PANEL_WIDTH = 400

_MODES = ("recent", "popular", "alphabetical")
_MODE_KEYS = {
    "recent": "tag_explorer.mode.recent",
    "popular": "tag_explorer.mode.popular",
    "alphabetical": "tag_explorer.mode.alphabetical",
}
_TEXT_ENTRY_TYPES = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


def _is_text_entry(widget):
    return isinstance(widget, _TEXT_ENTRY_TYPES)


class TagExplorerPanel(QWidget):
    """Non-modal tag list with sorting, filtering, editing and browsing."""

    hideRequested = Signal()
    browseRequested = Signal()
    showTagRequested = Signal(str, bool, bool, object)
    tagDeleted = Signal(str)
    tagMerged = Signal(str, str)

    def __init__(self, settings, tags_db, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tags_db = tags_db
        self._mode = "recent"
        self._rows = []
        self._items_by_name = {}
        self._mode_buttons = {}

        self.setObjectName("tagExplorerPanel")
        self.setWindowTitle(tr("tag_explorer.title"))
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedWidth(TAG_EXPLORER_PANEL_WIDTH)
        self.setStyleSheet(styles.DIALOG + "\n" + styles.TAG_EXPLORER_PANEL)

        self._build_ui()
        self._install_key_filters()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget(self)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(10, 10, 10, 10)
        body_layout.setSpacing(8)

        title = QLabel(tr("tag_explorer.title"), body)
        title.setStyleSheet(styles.BOLD_LABEL)
        body_layout.addWidget(title)

        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(6)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        mode_tooltip = tr("tag_explorer.mode_tooltip")
        for mode in _MODES:
            button = QPushButton(tr(_MODE_KEYS[mode]), body)
            button.setObjectName("tagExplorerModeButton")
            button.setCheckable(True)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setToolTip(mode_tooltip)
            self._mode_group.addButton(button)
            button.clicked.connect(
                lambda _checked=False, m=mode: self._set_mode(m)
            )
            self._mode_buttons[mode] = button
            mode_row.addWidget(button, 1)
        body_layout.addLayout(mode_row)
        self._sync_mode_buttons()

        self.filter_selector = TagSelectorComponent(
            self.tags_db, body, input_only=True
        )
        self.filter_selector.line_edit.setObjectName("tagExplorerFilter")
        self.filter_selector.line_edit.setPlaceholderText(
            tr("tag_explorer.filter_placeholder")
        )
        self.filter_selector.line_edit.setToolTip(
            tr("tag_explorer.filter_tooltip")
        )
        self.filter_selector.line_edit.textChanged.connect(self._apply_filter)
        self.filter_selector.line_edit.returnPressed.connect(
            self.focus_list
        )
        body_layout.addWidget(self.filter_selector)

        self.tag_list = QListWidget(body)
        self.tag_list.setObjectName("tagExplorerList")
        self.tag_list.setSelectionMode(QListWidget.SingleSelection)
        self.tag_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body_layout.addWidget(self.tag_list, 1)
        outer.addWidget(body, 1)

        footer = QFrame(self)
        footer.setObjectName("tagExplorerFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(10, 8, 10, 10)
        footer_layout.setSpacing(6)

        preview_label = QLabel(
            tr("tag_explorer.preview_filters_label"), footer
        )
        preview_label.setStyleSheet(styles.BOLD_LABEL)
        preview_tooltip = tr("tag_explorer.preview_filters_tooltip")
        preview_label.setToolTip(preview_tooltip)
        footer_layout.addWidget(preview_label)

        skip_row = QHBoxLayout()
        skip_row.setContentsMargins(0, 0, 0, 0)
        skip_row.setSpacing(12)
        self.skip_images_cb = QCheckBox(
            tr("browse_panel.filter.skip_images"), footer
        )
        self.skip_videos_cb = QCheckBox(
            tr("browse_panel.filter.skip_videos"), footer
        )
        for checkbox in (self.skip_images_cb, self.skip_videos_cb):
            checkbox.setToolTip(preview_tooltip)
        self.skip_images_cb.toggled.connect(
            self._on_skip_images_toggled
        )
        self.skip_videos_cb.toggled.connect(
            self._on_skip_videos_toggled
        )
        skip_row.addWidget(self.skip_images_cb)
        skip_row.addWidget(self.skip_videos_cb)
        skip_row.addStretch(1)
        footer_layout.addLayout(skip_row)

        score_row = QHBoxLayout()
        score_row.setContentsMargins(0, 0, 0, 0)
        score_row.setSpacing(6)
        self.score_cb = QCheckBox(
            tr("browse_panel.filter.score_below"), footer
        )
        self.score_cb.setToolTip(preview_tooltip)
        self.score_spin = QSpinBox(footer)
        self.score_spin.setRange(-99, 99)
        self.score_spin.setValue(0)
        self.score_spin.setFixedWidth(56)
        self.score_spin.setAlignment(Qt.AlignCenter)
        self.score_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.score_spin.setToolTip(preview_tooltip)
        self.score_spin.setEnabled(False)
        self.score_cb.toggled.connect(self._on_score_toggled)
        score_row.addWidget(self.score_cb)
        score_row.addWidget(self.score_spin)
        score_row.addStretch(1)
        footer_layout.addLayout(score_row)

        hide_row = QHBoxLayout()
        hide_row.setContentsMargins(0, 0, 0, 0)
        self.hide_btn = QPushButton(tr("tag_explorer.hide_btn"), footer)
        self.hide_btn.setObjectName("tagExplorerHideButton")
        self.hide_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.hide_btn.clicked.connect(self.hideRequested.emit)
        hide_row.addWidget(self.hide_btn, 1)
        footer_layout.addLayout(hide_row)
        outer.addWidget(footer)

    def _row_button(self, icon, tooltip, parent):
        button = QPushButton(parent)
        button.setIcon(icon)
        button.setIconSize(QSize(16, 16))
        button.setFlat(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(24, 24)
        button.setToolTip(tooltip)
        button.setStyleSheet(styles.ICON_BUTTON)
        return button

    # ------------------------------------------------------------------
    # Data / list
    # ------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self.reload()
        self.focus_list()

    def focus_list(self):
        self.tag_list.setFocus(Qt.OtherFocusReason)

    def reload(self, select_tag=None):
        """Re-read the tag statistics and rebuild the list, keeping the
        selected tag when possible."""
        if select_tag is None:
            select_tag = self._current_tag_name()
        self._rows = self.tags_db.tag_overview()
        self._populate_list(select_tag)

    def _current_tag_name(self):
        item = self.tag_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _apply_filter(self, *_args):
        self._populate_list(self._current_tag_name())

    def _visible_rows(self):
        needle = self.filter_selector.line_edit.text().strip().casefold()
        rows = self._rows
        if needle:
            rows = [
                row for row in rows
                if needle in row["name"].casefold()
            ]
        if self._mode == "recent":
            key = lambda row: (
                -row["last_assigned"], row["name"].casefold(), row["name"]
            )
        elif self._mode == "popular":
            key = lambda row: (
                -row["entries"], row["name"].casefold(), row["name"]
            )
        else:
            key = lambda row: (row["name"].casefold(), row["name"])
        return sorted(rows, key=key)

    def _populate_list(self, selected=None):
        rows = self._visible_rows()
        self.tag_list.blockSignals(True)
        self.tag_list.clear()
        self._items_by_name = {}
        for row in rows:
            name = row["name"]
            count = row["entries"]

            item = QListWidgetItem()
            item.setData(Qt.UserRole, name)

            widget = QWidget(self.tag_list)
            row_layout = QHBoxLayout(widget)
            row_layout.setContentsMargins(6, 2, 2, 2)
            row_layout.setSpacing(4)

            name_label = QLabel(name, widget)
            name_label.setStyleSheet(styles.FILE_TAG_ROW)
            name_label.setToolTip(name)
            name_label.setSizePolicy(
                QSizePolicy.Expanding, QSizePolicy.Preferred
            )
            row_layout.addWidget(name_label, 1)

            count_label = QLabel(f"({count})", widget)
            count_label.setStyleSheet(styles.TAG_COUNT)
            count_label.setToolTip(
                tr_plural("tag_explorer.occurrence_count", count)
            )
            row_layout.addWidget(count_label)

            edit_btn = self._row_button(
                icons.pencil_icon(), tr("tag_explorer.edit_tooltip"), widget
            )
            edit_btn.clicked.connect(
                lambda _checked=False, n=name: self._edit_tag(n)
            )
            row_layout.addWidget(edit_btn)

            show_btn = self._row_button(
                icons.magnifier_icon(), tr("tag_explorer.search_tooltip"),
                widget,
            )
            show_btn.clicked.connect(
                lambda _checked=False, n=name: self._request_show_tag(n)
            )
            row_layout.addWidget(show_btn)

            item.setSizeHint(widget.sizeHint())
            self.tag_list.addItem(item)
            self.tag_list.setItemWidget(item, widget)
            self._install_row_key_filters(widget)
            self._items_by_name[name] = item
        self.tag_list.blockSignals(False)

        item = self._items_by_name.get(selected)
        if item is not None:
            self.tag_list.setCurrentItem(item)
            item.setSelected(True)
        elif self.tag_list.count():
            self.tag_list.setCurrentRow(0)

    # ------------------------------------------------------------------
    # Modes
    # ------------------------------------------------------------------
    def _sync_mode_buttons(self):
        for mode, button in self._mode_buttons.items():
            button.setChecked(mode == self._mode)

    def _set_mode(self, mode):
        if mode not in _MODES or mode == self._mode:
            self._sync_mode_buttons()
            return
        self._mode = mode
        self._sync_mode_buttons()
        self._populate_list()

    # ------------------------------------------------------------------
    # Tag-preview filters (do not change the tag list / counts)
    # ------------------------------------------------------------------
    def _on_skip_images_toggled(self, checked):
        if checked and self.skip_videos_cb.isChecked():
            self.skip_videos_cb.blockSignals(True)
            self.skip_videos_cb.setChecked(False)
            self.skip_videos_cb.blockSignals(False)

    def _on_skip_videos_toggled(self, checked):
        if checked and self.skip_images_cb.isChecked():
            self.skip_images_cb.blockSignals(True)
            self.skip_images_cb.setChecked(False)
            self.skip_images_cb.blockSignals(False)

    def _on_score_toggled(self, checked):
        self.score_spin.setEnabled(checked)

    def preview_options(self):
        return {
            "skip_images": self.skip_images_cb.isChecked(),
            "skip_videos": self.skip_videos_cb.isChecked(),
            "min_score": (
                int(self.score_spin.value())
                if self.score_cb.isChecked() else None
            ),
        }

    def _request_show_tag(self, name):
        options = self.preview_options()
        self.showTagRequested.emit(
            name,
            options["skip_images"],
            options["skip_videos"],
            options["min_score"],
        )

    def _step_mode(self, delta):
        """Move to the previous/next mode without wrapping."""
        index = _MODES.index(self._mode) + delta
        if index < 0 or index >= len(_MODES):
            return
        self._set_mode(_MODES[index])

    # ------------------------------------------------------------------
    # Edit action
    # ------------------------------------------------------------------
    def _edit_tag(self, name):
        dialog = TagEditDialog(self.tags_db, name, self)
        dialog.exec()
        deleted = dialog.deleted
        deleted_tag = dialog.deleted_tag
        changed = dialog.changed
        source = dialog.source_tag
        target = dialog.target_tag
        dialog.deleteLater()
        if deleted:
            self.reload()
            self.tagDeleted.emit(deleted_tag or name)
        elif changed:
            self.reload(select_tag=target)
            self.tagMerged.emit(source, target)
        if self.isVisible():
            self.activateWindow()
            self.focus_list()

    # ------------------------------------------------------------------
    # Keyboard handling
    # ------------------------------------------------------------------
    def _install_key_filter(self, widget):
        widget.installEventFilter(self)

    def _install_key_filters(self):
        self._install_key_filter(self)
        for widget in self.findChildren(QWidget):
            self._install_key_filter(widget)

    def _install_row_key_filters(self, row):
        self._install_key_filter(row)
        for widget in row.findChildren(QWidget):
            self._install_key_filter(widget)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            # Text entry owns its keys: letters filter the list, Left/Right
            # move the cursor.  Leaving the field is done with the mouse,
            # Tab, or Enter (which moves focus to the list).
            if not _is_text_entry(obj):
                if self._is_browse_toggle_key(event):
                    self.browseRequested.emit()
                    event.accept()
                    return True
                if (self._is_panel_toggle_key(event)
                        or self._is_cancel_key(event)):
                    self.hideRequested.emit()
                    event.accept()
                    return True
                if (event.key() in (Qt.Key_Left, Qt.Key_Right)
                        and event.modifiers() == Qt.NoModifier):
                    delta = -1 if event.key() == Qt.Key_Left else 1
                    if obj in self._mode_buttons.values():
                        self._step_mode(delta)
                        button = self._mode_buttons.get(self._mode)
                        if button is not None:
                            button.setFocus(Qt.OtherFocusReason)
                        event.accept()
                        return True
                    if obj is self.tag_list or obj is self.tag_list.viewport():
                        self._step_mode(delta)
                        self.focus_list()
                    elif isinstance(obj, QWidget) and self.tag_list.isAncestorOf(obj):
                        # The receiver can be a row action button that the
                        # rebuild would destroy; defer it until Qt is done
                        # delivering this key event.
                        QTimer.singleShot(
                            0, lambda d=delta: self._step_mode_from_row(d)
                        )
                    else:
                        return super().eventFilter(obj, event)
                    event.accept()
                    return True
        return super().eventFilter(obj, event)

    def _step_mode_from_row(self, delta):
        if not self.isVisible():
            return
        self._step_mode(delta)
        self.focus_list()

    def _is_panel_toggle_key(self, event):
        nav_keys = self.settings.get("navigation_keys", default={})
        return matches_any(
            event, nav_keys.get("show_tag_explorer_panel", ["E"])
        )

    def _is_browse_toggle_key(self, event):
        nav_keys = self.settings.get("navigation_keys", default={})
        return matches_any(event, nav_keys.get("show_browse_panel", ["B"]))

    def _is_cancel_key(self, event):
        file_keys = self.settings.get("file_dialog", default={})
        return matches_any(event, file_keys.get("cancel", ["Escape"]))
