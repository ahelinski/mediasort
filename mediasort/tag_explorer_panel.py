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
  entries scored below a threshold / only whole-file tags / only timestamp
  entries).  They affect only the files and occurrences selected by the
  magnifier and its tag-browse sequence; the tag list and its counts never
  change.

Recent orders by the latest assignment in the tag's subtree, Popular by
the number of occurrences in the subtree (timestamps included as separate
occurrences), Alphabetical case-insensitively.  The list covers stored tags
and their virtual ancestors, matching the branching-tag model used
elsewhere.  The magnifier preview always orders its files by their highest
score for the tag, from highest to lowest.
"""
from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSizePolicy, QSpinBox, QStyle, QStyledItemDelegate, QTextEdit, QToolTip,
    QVBoxLayout, QWidget,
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
_TAG_ROW_HEIGHT = 28
_ACTION_SIZE = 24


def _is_text_entry(widget):
    return isinstance(widget, _TEXT_ENTRY_TYPES)


class _TagRowDelegate(QStyledItemDelegate):
    """Paint a tag row without creating a widget per item.

    The row shows the tag path, its occurrence count and the two icon
    actions.  Only the visible rows are painted, and the icons are drawn
    from one cached pair of QIcons for the whole list.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._edit_icon = icons.pencil_icon()
        self._show_icon = icons.magnifier_icon()

    def sizeHint(self, option, index):
        return QSize(0, _TAG_ROW_HEIGHT)

    @staticmethod
    def action_rects(rect):
        top = rect.top() + max(0, (rect.height() - _ACTION_SIZE) // 2)
        show_rect = QRect(
            rect.right() - _ACTION_SIZE - 1, top,
            _ACTION_SIZE, _ACTION_SIZE,
        )
        edit_rect = QRect(
            show_rect.left() - _ACTION_SIZE, top,
            _ACTION_SIZE, _ACTION_SIZE,
        )
        return edit_rect, show_rect

    def paint(self, painter, option, index):
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        if selected:
            painter.fillRect(rect, QColor(styles.COLOR_BORDER))

        edit_rect, show_rect = self.action_rects(rect)
        self._edit_icon.paint(
            painter, edit_rect, Qt.AlignCenter,
            QIcon.Mode.Normal, QIcon.State.Off,
        )
        self._show_icon.paint(
            painter, show_rect, Qt.AlignCenter,
            QIcon.Mode.Normal, QIcon.State.Off,
        )

        name = str(index.data(Qt.UserRole) or "")
        count = int(index.data(Qt.UserRole + 1) or 0)
        metrics = option.fontMetrics

        count_text = f"({count})"
        count_width = metrics.horizontalAdvance(count_text)
        count_right = edit_rect.left() - 6
        count_left = count_right - count_width
        count_rect = QRect(
            count_left, rect.top(), count_width, rect.height()
        )
        painter.setPen(QColor(styles.COLOR_TEXT_MUTED))
        painter.drawText(
            count_rect, Qt.AlignVCenter | Qt.AlignRight, count_text
        )

        name_left = rect.left() + 6
        name_width = max(0, count_left - 6 - name_left)
        name_rect = QRect(
            name_left, rect.top(), name_width, rect.height()
        )
        painter.setPen(QColor(styles.COLOR_TEXT))
        painter.drawText(
            name_rect, Qt.AlignVCenter | Qt.AlignLeft,
            metrics.elidedText(name, Qt.ElideRight, name_width),
        )
        painter.restore()

    def helpEvent(self, event, view, option, index):
        if event.type() == QEvent.ToolTip:
            edit_rect, show_rect = self.action_rects(option.rect)
            pos = event.pos()
            if edit_rect.contains(pos):
                QToolTip.showText(
                    event.globalPos(), tr("tag_explorer.edit_tooltip"), view
                )
                return True
            if show_rect.contains(pos):
                QToolTip.showText(
                    event.globalPos(), tr("tag_explorer.search_tooltip"), view
                )
                return True
            name = str(index.data(Qt.UserRole) or "")
            count = int(index.data(Qt.UserRole + 1) or 0)
            QToolTip.showText(
                event.globalPos(),
                f"{name}\n{tr_plural('tag_explorer.occurrence_count', count)}",
                view,
            )
            return True
        return super().helpEvent(event, view, option, index)


class _TagListWidget(QListWidget):
    """The tag list; handles the delegate's pencil / magnifier clicks."""

    editRequested = Signal(str)
    showRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._row_delegate = _TagRowDelegate(self)
        self.setItemDelegate(self._row_delegate)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def _action_at(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None, ""
        edit_rect, show_rect = self._row_delegate.action_rects(
            self.visualRect(index)
        )
        name = str(index.data(Qt.UserRole) or "")
        if edit_rect.contains(pos):
            return "edit", name
        if show_rect.contains(pos):
            return "show", name
        return None, ""

    def mouseMoveEvent(self, event):
        action, _name = self._action_at(event.position().toPoint())
        self.viewport().setCursor(
            Qt.PointingHandCursor if action else Qt.ArrowCursor
        )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.viewport().setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            action, name = self._action_at(pos)
            if action:
                index = self.indexAt(pos)
                if index.isValid():
                    self.setCurrentIndex(index)
                if action == "edit":
                    self.editRequested.emit(name)
                else:
                    self.showRequested.emit(name)
                event.accept()
                return
        super().mouseReleaseEvent(event)


class TagExplorerPanel(QWidget):
    """Non-modal tag list with sorting, filtering, editing and browsing."""

    hideRequested = Signal()
    browseRequested = Signal()
    showTagRequested = Signal(str, object)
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

        self.tag_list = _TagListWidget(body)
        self.tag_list.setObjectName("tagExplorerList")
        self.tag_list.setSelectionMode(QListWidget.SingleSelection)
        self.tag_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tag_list.editRequested.connect(self._edit_tag)
        self.tag_list.showRequested.connect(self._request_show_tag)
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

        only_row = QHBoxLayout()
        only_row.setContentsMargins(0, 0, 0, 0)
        only_row.setSpacing(12)
        self.only_tag_cb = QCheckBox(
            tr("tag_explorer.preview.only_tag"), footer
        )
        self.only_timestamp_cb = QCheckBox(
            tr("tag_explorer.preview.only_timestamp"), footer
        )
        self.only_tag_cb.setToolTip(
            tr("tag_explorer.preview.only_tag_tooltip")
        )
        self.only_timestamp_cb.setToolTip(
            tr("tag_explorer.preview.only_timestamp_tooltip")
        )
        self.only_tag_cb.toggled.connect(self._on_only_tag_toggled)
        self.only_timestamp_cb.toggled.connect(
            self._on_only_timestamp_toggled
        )
        only_row.addWidget(self.only_tag_cb)
        only_row.addWidget(self.only_timestamp_cb)
        only_row.addStretch(1)
        footer_layout.addLayout(only_row)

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

            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, name)
            item.setData(Qt.UserRole + 1, count)
            item.setSizeHint(QSize(0, _TAG_ROW_HEIGHT))
            self.tag_list.addItem(item)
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

    def _on_only_tag_toggled(self, checked):
        if checked and self.only_timestamp_cb.isChecked():
            self.only_timestamp_cb.blockSignals(True)
            self.only_timestamp_cb.setChecked(False)
            self.only_timestamp_cb.blockSignals(False)

    def _on_only_timestamp_toggled(self, checked):
        if checked and self.only_tag_cb.isChecked():
            self.only_tag_cb.blockSignals(True)
            self.only_tag_cb.setChecked(False)
            self.only_tag_cb.blockSignals(False)

    def preview_options(self):
        return {
            "skip_images": self.skip_images_cb.isChecked(),
            "skip_videos": self.skip_videos_cb.isChecked(),
            "only_tag": self.only_tag_cb.isChecked(),
            "only_timestamp": self.only_timestamp_cb.isChecked(),
            "min_score": (
                int(self.score_spin.value())
                if self.score_cb.isChecked() else None
            ),
        }

    def _request_show_tag(self, name):
        self.showTagRequested.emit(name, self.preview_options())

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
                    else:
                        return super().eventFilter(obj, event)
                    event.accept()
                    return True
        return super().eventFilter(obj, event)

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
