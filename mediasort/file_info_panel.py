"""File Info Panel (default key: T).

Non-modal right-side panel for the current file.  It has two sections:

* **File** - name, size, folder and created/updated timestamps, plus the
  Move / Copy / Delete actions for the current file;
* **Tags** - a tag field (with suggestions and support for new names), the
  ten most recently used tags, Tag / Timestamp buttons (also Enter /
  Shift+Enter), and the current file's tags with the same per-entry actions
  as the tag overlay.

The panel is a separate tool window, like the Browse panel on the left, and
does not pause the video.  Tag changes and file actions are requested via
signals so MainWindow remains the single owner of the media/tag state.
"""
from bisect import bisect_right
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTextEdit,
    QVBoxLayout, QWidget,
)

from . import icons, styles
from .i18n import tr
from .key_utils import matches_any
from .tag_selector import TagSelectorComponent

FILE_INFO_PANEL_WIDTH = 400

_TEXT_ENTRY_TYPES = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
_NO_VALUE = "\u2014"


def _is_text_entry(widget):
    return isinstance(widget, _TEXT_ENTRY_TYPES)


def _format_size(size):
    """Human-readable file size (binary units)."""
    size = max(int(size or 0), 0)
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= 1024.0
        if value < 1024.0 or unit == "PB":
            return f"{value:.1f} {unit}"
    return f"{size} B"


def _format_timestamp(timestamp):
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    except (OSError, OverflowError, ValueError):
        return _NO_VALUE


def _format_ts(seconds):
    seconds = max(int(seconds or 0), 0)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


class FileInfoPanel(QWidget):
    """Non-modal File Info / tag panel shown on the right side."""

    moveRequested = Signal()
    copyRequested = Signal()
    deleteRequested = Signal()
    hideRequested = Signal()
    addTagRequested = Signal(str, bool)
    removeTagRequested = Signal(str, object)
    changeScoreRequested = Signal(str, object, int)
    editTagRequested = Signal(str, object)
    seekRequested = Signal(int)

    def __init__(self, settings, tags_db, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tags_db = tags_db
        self._current_file = None
        self._is_video = False
        # (name, timestamp, label) for every row, used to highlight the
        # interval currently shown at the playback position.
        self._file_tag_rows = []
        self._current_second = 0
        self._last_second = None
        self._file_tags_scroll_value = 0
        self._file_tags_scroll_timer = QTimer(self)
        self._file_tags_scroll_timer.setSingleShot(True)
        self._file_tags_scroll_timer.timeout.connect(
            self._restore_file_tags_scroll
        )

        self.setObjectName("fileInfoPanel")
        self.setWindowTitle(tr("file_info.title"))
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_StyledBackground, True)
        # Do not let the panel background steal focus from the tag field
        # (the suggestion popup relies on the field keeping focus).
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedWidth(FILE_INFO_PANEL_WIDTH)
        self.setStyleSheet(styles.DIALOG + "\n" + styles.FILE_INFO_PANEL)

        self._build_ui()
        self._install_key_filters(self)
        self._reload_recent_tags()
        self._update_controls()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("fileInfoScroll")
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Parent the content to the scroll area before building sections:
        # TagSelector's suggestions popup uses self.window() as its parent,
        # so the content must already belong to the FileInfoPanel window
        # (otherwise the popup would be parented to the content widget).
        self.content = QWidget(self.scroll)
        self.content.setObjectName("fileInfoContent")
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(8, 8, 8, 8)
        content_layout.setSpacing(8)

        content_layout.addWidget(self._build_file_section())
        content_layout.addWidget(self._build_tags_section())
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll, 1)

        footer = QFrame(self)
        footer.setObjectName("fileInfoFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 8, 10, 10)
        footer_layout.setSpacing(8)
        self.hide_btn = QPushButton(tr("file_info.hide_btn"), footer)
        self.hide_btn.setObjectName("fileInfoHideButton")
        self.hide_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.hide_btn.clicked.connect(self.hideRequested.emit)
        footer_layout.addWidget(self.hide_btn, 1)
        outer.addWidget(footer)

    def _build_file_section(self):
        group = QGroupBox(tr("file_info.section.file"), self.content)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(3)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._name_value = self._add_info_row(
            form, "file_info.name_label"
        )
        self._size_value = self._add_info_row(
            form, "file_info.size_label"
        )
        self._folder_value = self._add_info_row(
            form, "file_info.folder_label"
        )
        self._created_value = self._add_info_row(
            form, "file_info.created_label"
        )
        self._updated_value = self._add_info_row(
            form, "file_info.updated_label"
        )
        layout.addLayout(form)

        button_row = QHBoxLayout()
        button_row.setSpacing(6)
        self.move_btn = QPushButton(tr("file_info.move_btn"), group)
        self.move_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.move_btn.clicked.connect(self.moveRequested.emit)
        button_row.addWidget(self.move_btn, 1)
        self.copy_btn = QPushButton(tr("file_info.copy_btn"), group)
        self.copy_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.copy_btn.clicked.connect(self.copyRequested.emit)
        button_row.addWidget(self.copy_btn, 1)
        self.delete_btn = QPushButton(tr("file_info.delete_btn"), group)
        self.delete_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.delete_btn.setToolTip(tr("file_info.delete_tooltip"))
        self.delete_btn.clicked.connect(self.deleteRequested.emit)
        button_row.addWidget(self.delete_btn, 1)
        layout.addLayout(button_row)
        return group

    def _build_tags_section(self):
        self.tags_group = QGroupBox(tr("file_info.section.tags"), self.content)
        self.tags_group.setObjectName("fileInfoTagsGroup")
        layout = QVBoxLayout(self.tags_group)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)

        self.tag_selector = TagSelectorComponent(
            self.tags_db, self.tags_group, input_only=True
        )
        self.tag_selector.line_edit.setPlaceholderText(
            tr("file_info.tag_placeholder")
        )
        self.tag_selector.line_edit.returnPressed.connect(
            self._on_tag_return_pressed
        )
        layout.addWidget(self.tag_selector)

        self.recent_label = QLabel(tr("tag_manage.recent_tags_label"), self.tags_group)
        layout.addWidget(self.recent_label)
        self.recent_list = QListWidget(self.tags_group)
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.currentItemChanged.connect(
            self._on_recent_current_changed
        )
        self.recent_list.itemClicked.connect(self._on_recent_clicked)
        layout.addWidget(self.recent_list)

        tag_buttons = QHBoxLayout()
        tag_buttons.setSpacing(6)
        self.tag_btn = QPushButton(tr("file_info.tag_btn"), self.tags_group)
        self.tag_btn.setStyleSheet(styles.PRIMARY_BUTTON)
        self.tag_btn.setToolTip(tr("file_info.tag_btn_tooltip"))
        self.tag_btn.clicked.connect(self._submit_file_tag)
        tag_buttons.addWidget(self.tag_btn, 1)
        self.timestamp_btn = QPushButton(
            tr("file_info.timestamp_btn"), self.tags_group
        )
        self.timestamp_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.timestamp_btn.setToolTip(
            tr("file_info.timestamp_btn_tooltip")
        )
        self.timestamp_btn.clicked.connect(self._submit_timestamp)
        tag_buttons.addWidget(self.timestamp_btn, 1)
        layout.addLayout(tag_buttons)

        self.file_tags_label = QLabel(
            tr("tag_manage.file_tags_label"), self.tags_group
        )
        layout.addWidget(self.file_tags_label)
        self.file_tags_list = QListWidget(self.tags_group)
        self.file_tags_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )
        self.file_tags_list.setMinimumHeight(160)
        layout.addWidget(self.file_tags_list)
        return self.tags_group

    def _add_info_row(self, form, label_key):
        label = QLabel(tr(label_key), self.content)
        value = QLabel(_NO_VALUE, self.content)
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        # A long file name / folder path with no natural break points can
        # make QLabel's minimumSizeHint wider than the fixed-width panel,
        # pushing the action buttons out of view.  Ignored horizontally
        # lets the layout wrap the value into the available width.
        value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        value.setMinimumWidth(0)
        form.addRow(label, value)
        return value

    # ------------------------------------------------------------------
    # File information
    # ------------------------------------------------------------------
    def set_current_file(self, path, kind):
        """Update the panel for the file currently shown by MainWindow."""
        path = str(path) if path else None
        file_changed = path != self._current_file
        self._current_file = path
        self._is_video = kind == "video"
        if file_changed:
            self._current_second = 0
            self._last_second = None
        self._update_file_info()
        self._reload_recent_tags()
        self._reload_file_tags(preserve_scroll=not file_changed)
        self._update_controls()
        self._update_active_highlight()

    def _update_file_info(self):
        if not self._current_file:
            for value in (
                self._name_value, self._size_value, self._folder_value,
                self._created_value, self._updated_value,
            ):
                value.setText(_NO_VALUE)
            return

        path = Path(self._current_file)
        self._name_value.setText(path.name)
        self._folder_value.setText(str(path.parent))
        try:
            stat = path.stat()
        except OSError:
            self._size_value.setText(_NO_VALUE)
            self._created_value.setText(_NO_VALUE)
            self._updated_value.setText(_NO_VALUE)
            return
        self._size_value.setText(_format_size(stat.st_size))
        # st_birthtime exists on some platforms (macOS/BSD, Windows builds);
        # on Linux the best available creation-like value is st_ctime.
        created = getattr(stat, "st_birthtime", None)
        if created is None:
            created = stat.st_ctime
        self._created_value.setText(_format_timestamp(created))
        self._updated_value.setText(_format_timestamp(stat.st_mtime))

    def _update_controls(self):
        has_file = bool(self._current_file)
        for button in (self.move_btn, self.copy_btn, self.delete_btn):
            button.setEnabled(has_file)
        self.tag_selector.setEnabled(has_file)
        self.tag_btn.setEnabled(has_file)
        self.timestamp_btn.setEnabled(has_file and self._is_video)
        self.recent_list.setEnabled(has_file)
        self.file_tags_list.setEnabled(has_file)

    def focus_primary(self):
        self.tag_selector.focus_input()

    # ------------------------------------------------------------------
    # Recent tags
    # ------------------------------------------------------------------
    def _reload_recent_tags(self):
        names = self.tags_db.recent_assigned_tags(limit=10)
        self.recent_list.blockSignals(True)
        self.recent_list.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, name)
            self.recent_list.addItem(item)
        self.recent_list.blockSignals(False)

        visible = bool(names)
        self.recent_label.setVisible(visible)
        self.recent_list.setVisible(visible)
        if visible:
            row_height = self.recent_list.sizeHintForRow(0)
            if row_height <= 0:
                row_height = self.recent_list.fontMetrics().height() + 6
            self.recent_list.setFixedHeight(
                row_height * len(names)
                + 2 * self.recent_list.frameWidth()
                + 4
            )

    def _on_recent_current_changed(self, current, _previous):
        if current is not None:
            self.tag_selector.line_edit.setText(
                current.data(Qt.UserRole)
            )

    def _on_recent_clicked(self, item):
        if item is not None:
            self.tag_selector.line_edit.setText(item.data(Qt.UserRole))
            self.tag_selector.focus_input()

    # ------------------------------------------------------------------
    # File's tags
    # ------------------------------------------------------------------
    def _reload_file_tags(self, preserve_scroll=True):
        # Rebuilding the list with clear() resets its vertical scrollbar.
        # Keep the position while the same file's tags are refreshed; a
        # different file starts at the top.  The actual restore is also
        # queued once so it happens after the new rows have been laid out.
        scroll_bar = self.file_tags_list.verticalScrollBar()
        self._file_tags_scroll_timer.stop()
        if preserve_scroll:
            self._file_tags_scroll_value = scroll_bar.value()
        else:
            self._file_tags_scroll_value = 0
        self.file_tags_list.clear()
        self._file_tag_rows = []
        if not self._current_file:
            scroll_bar.setValue(0)
            return
        tags = self.tags_db.file_tags_scored(self._current_file)
        # Whole-file tags first alphabetically, then timestamp tags by time
        # and name.
        tags.sort(key=lambda tag: (
            0 if tag[1] is None else 1,
            tag[1] if tag[1] is not None else 0,
            tag[0].lower(),
        ))
        for name, timestamp_sec, score in tags:
            parts = [name]
            if score:
                parts.append(str(score))
            if timestamp_sec is not None:
                parts.append(_format_ts(timestamp_sec))
            text = " | ".join(parts)

            row_widget = QWidget(self.file_tags_list)
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(6, 2, 6, 2)

            label = QLabel(text, row_widget)
            label.setStyleSheet(styles.FILE_TAG_ROW)
            label.setToolTip(text)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row_layout.addWidget(label, 1)

            down_btn = self._score_button(
                "\u2212", tr("tag_manage.score_down_tooltip"), row_widget
            )
            down_btn.clicked.connect(
                lambda _checked=False, n=name, t=timestamp_sec:
                self.changeScoreRequested.emit(n, t, -1)
            )
            row_layout.addWidget(down_btn)
            up_btn = self._score_button(
                "+", tr("tag_manage.score_up_tooltip"), row_widget
            )
            up_btn.clicked.connect(
                lambda _checked=False, n=name, t=timestamp_sec:
                self.changeScoreRequested.emit(n, t, +1)
            )
            row_layout.addWidget(up_btn)

            if timestamp_sec is not None:
                go_to_btn = self._row_button(
                    icons.magnifier_icon(),
                    tr("tag_manage.show_tooltip"),
                    row_widget,
                )
                go_to_btn.clicked.connect(
                    lambda _checked=False, t=timestamp_sec:
                    self.seekRequested.emit(int(t))
                )
                row_layout.addWidget(go_to_btn)

            edit_btn = self._row_button(
                icons.pencil_icon(), tr("tag_manage.edit_tooltip"), row_widget
            )
            edit_btn.clicked.connect(
                lambda _checked=False, n=name, t=timestamp_sec:
                self.editTagRequested.emit(n, t)
            )
            row_layout.addWidget(edit_btn)

            delete_btn = self._row_button(
                icons.trash_icon(), tr("tag_manage.remove_tooltip"), row_widget
            )
            delete_btn.clicked.connect(
                lambda _checked=False, n=name, t=timestamp_sec:
                self.removeTagRequested.emit(n, t)
            )
            row_layout.addWidget(delete_btn)

            item = QListWidgetItem()
            item.setSizeHint(QSize(0, row_widget.sizeHint().height()))
            self.file_tags_list.addItem(item)
            self.file_tags_list.setItemWidget(item, row_widget)
            self._file_tag_rows.append((name, timestamp_sec, label))
            self._install_key_filters(row_widget)

        self._update_active_highlight()
        scroll_bar.setValue(self._file_tags_scroll_value)
        if preserve_scroll:
            self._file_tags_scroll_timer.start(0)

    def _restore_file_tags_scroll(self):
        self.file_tags_list.verticalScrollBar().setValue(
            self._file_tags_scroll_value
        )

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

    def _score_button(self, text, tooltip, parent):
        button = QPushButton(text, parent)
        button.setFlat(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(20, 20)
        button.setToolTip(tooltip)
        button.setStyleSheet(styles.SCORE_BUTTON)
        return button

    # ------------------------------------------------------------------
    # Playback highlight
    # ------------------------------------------------------------------
    def set_playback_ms(self, position_ms):
        """Follow the video so the active timestamp interval is highlighted."""
        if not self.isVisible() or not self._is_video or not self._current_file:
            return
        second = max(int(position_ms), 0) // 1000
        if second == self._last_second:
            return
        self._last_second = second
        self._current_second = second
        self._update_active_highlight()

    def _update_active_highlight(self):
        active_timestamp = None
        if self._is_video:
            timestamps = sorted(
                ts for _name, ts, _label in self._file_tag_rows
                if ts is not None
            )
            index = bisect_right(timestamps, self._current_second) - 1
            if index >= 0:
                active_timestamp = timestamps[index]
        for _name, timestamp_sec, label in self._file_tag_rows:
            active = (
                timestamp_sec is not None
                and timestamp_sec == active_timestamp
            )
            wanted = (
                styles.FILE_TAG_ACTIVE if active else styles.FILE_TAG_ROW
            )
            if label.property("file_tag_active") != active:
                label.setProperty("file_tag_active", active)
                label.setStyleSheet(wanted)

    # ------------------------------------------------------------------
    # Tag entry
    # ------------------------------------------------------------------
    def _on_tag_return_pressed(self):
        if QApplication.keyboardModifiers() & Qt.ShiftModifier:
            self._submit_timestamp()
        else:
            self._submit_file_tag()

    def _submit_file_tag(self):
        self._submit_tag(as_timestamp=False)

    def _submit_timestamp(self):
        self._submit_tag(as_timestamp=True)

    def _submit_tag(self, as_timestamp):
        if not self._current_file:
            return
        if as_timestamp and not self._is_video:
            return
        text = self.tag_selector.line_edit.text().strip()
        name = self.tags_db.normalize_tag(text)
        if not name:
            return
        # Clear before emitting: MainWindow refreshes the panel synchronously.
        self.tag_selector.clear_input()
        self.tag_selector.focus_input()
        self.addTagRequested.emit(name, bool(as_timestamp))

    # ------------------------------------------------------------------
    # Keyboard handling (panel-local toggle / hide)
    # ------------------------------------------------------------------
    def _install_key_filters(self, root):
        root.installEventFilter(self)
        for widget in root.findChildren(QWidget):
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            if not _is_text_entry(obj):
                navigation_keys = self.settings.get(
                    "navigation_keys", default={}
                )
                if matches_any(
                    event,
                    navigation_keys.get("show_manage_tags_dialog", ["T"]),
                ):
                    self.hideRequested.emit()
                    event.accept()
                    return True
                if event.key() == Qt.Key_Escape:
                    self.hideRequested.emit()
                    event.accept()
                    return True
        return super().eventFilter(obj, event)
