"""Shared tag entry editor.

Edits one tag entry: name, pending score and, for timestamp tags, the time
with -1s/+1s buttons. The video tag overlay and the File Info Panel open it
through ``edit_tag_entry``; it is not a standalone tag-management window.
"""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel,
    QMessageBox,
)

from .tags_db import MAX_TAG_LENGTH
from .i18n import tr
from . import icons, styles
from .tag_suggestions import TagSuggestionBox
from .cut_dialog import parse_time_to_ms


def _format_ts(seconds):
    seconds = max(int(seconds or 0), 0)
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"


class _TagEditDialog(QDialog):
    """Form for one tag entry of the current file.

    Besides the tag name and (for timestamp tags) the time, the form shows
    the entry's score with pending +/- buttons and, next to the time field,
    -1s/+1s buttons for changing the timestamp. A magnifier (timestamp tags
    only) jumps to the moment currently typed, and a trash button removes
    this entry from the file. Score and time changes are applied by the
    caller after Save; deleting closes the dialog and is applied right away
    by ``edit_tag_entry``.
    """

    def __init__(self, name, timestamp_sec, score, tags_db,
                 on_show_timestamp=None, parent=None):
        super().__init__(parent)
        self.tags_db = tags_db
        self._on_show_timestamp = on_show_timestamp
        self._score = int(score or 0)
        self.result_name = None
        self.result_timestamp = timestamp_sec
        self.result_score = self._score
        self.delete_requested = False

        self.setWindowTitle(tr("tag_manage.edit_title"))
        self.setStyleSheet(styles.DIALOG)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("tag_manage.edit_name_label"), self))
        self.name_edit = QLineEdit(name, self)
        self.name_edit.setMaxLength(MAX_TAG_LENGTH)
        layout.addWidget(self.name_edit)
        # Same autocomplete popup as the other tag fields.
        self._suggestions = TagSuggestionBox(self, self.name_edit, tags_db.all_tags)

        score_row = QHBoxLayout()
        self.score_label = QLabel(self)
        score_row.addWidget(self.score_label)
        score_down = self._small_button(
            "\u2212", tr("tag_manage.score_down_tooltip")
        )
        score_down.clicked.connect(
            lambda _checked=False: self._change_pending_score(-1)
        )
        score_row.addWidget(score_down)
        score_up = self._small_button(
            "+", tr("tag_manage.score_up_tooltip")
        )
        score_up.clicked.connect(
            lambda _checked=False: self._change_pending_score(+1)
        )
        score_row.addWidget(score_up)
        score_row.addStretch(1)
        layout.addLayout(score_row)

        self.time_edit = None
        if timestamp_sec is not None:
            layout.addWidget(QLabel(tr("tag_manage.edit_time_label"), self))
            time_row = QHBoxLayout()
            self.time_edit = QLineEdit(_format_ts(timestamp_sec), self)
            time_row.addWidget(self.time_edit, 1)
            time_minus = self._small_button(
                "\u22121s", tr("tag_manage.edit_time_minus_tooltip")
            )
            time_minus.clicked.connect(
                lambda _checked=False: self._step_time(-1)
            )
            time_row.addWidget(time_minus)
            time_plus = self._small_button(
                "+1s", tr("tag_manage.edit_time_plus_tooltip")
            )
            time_plus.clicked.connect(
                lambda _checked=False: self._step_time(+1)
            )
            time_row.addWidget(time_plus)
            layout.addLayout(time_row)

        btn_row = QHBoxLayout()
        if timestamp_sec is not None and on_show_timestamp is not None:
            show_btn = self._icon_button(
                icons.magnifier_icon(), tr("tag_manage.show_tooltip")
            )
            show_btn.clicked.connect(self._show_timestamp)
            btn_row.addWidget(show_btn)
        delete_btn = self._icon_button(
            icons.trash_icon(), tr("tag_manage.remove_tooltip")
        )
        delete_btn.clicked.connect(self._request_delete)
        btn_row.addWidget(delete_btn)
        btn_row.addStretch(1)

        save_btn = QPushButton(tr("tag_manage.edit_save_btn"), self)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)
        cancel_btn = QPushButton(tr("tag_manage.edit_cancel_btn", cancel_key="Esc"), self)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self._update_score_label()
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _small_button(self, text, tooltip):
        """Compact button for the pending score and -1s/+1s controls."""
        button = QPushButton(text, self)
        button.setFlat(True)
        button.setAutoDefault(False)
        button.setDefault(False)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(38, 24)
        button.setToolTip(tooltip)
        button.setStyleSheet(styles.SCORE_BUTTON)
        return button

    def _icon_button(self, icon, tooltip):
        button = QPushButton(self)
        button.setIcon(icon)
        button.setIconSize(QSize(16, 16))
        button.setFixedSize(24, 24)
        button.setFlat(True)
        button.setAutoDefault(False)
        button.setDefault(False)
        button.setCursor(Qt.PointingHandCursor)
        button.setToolTip(tooltip)
        button.setStyleSheet(styles.ICON_BUTTON)
        return button

    def _update_score_label(self):
        self.score_label.setText(
            tr("tag_manage.edit_score_label", score=self._score)
        )

    def _change_pending_score(self, delta):
        self._score += delta
        self._update_score_label()

    def _parse_time_field(self):
        total_ms = parse_time_to_ms(self.time_edit.text())
        if total_ms is None:
            QMessageBox.warning(
                self, tr("tag_manage.edit_title"),
                tr("tag_manage.edit_time_invalid"),
            )
            return None
        return max(0, int(round(total_ms / 1000)))

    def _step_time(self, delta):
        if self.time_edit is None:
            return
        current = self._parse_time_field()
        if current is None:
            return
        value = max(0, current + delta)
        self.time_edit.setText(_format_ts(value))
        self.time_edit.setCursorPosition(len(self.time_edit.text()))

    def _show_timestamp(self):
        if self._on_show_timestamp is None or self.time_edit is None:
            return
        current = self._parse_time_field()
        if current is None:
            return
        self._on_show_timestamp(current)

    def _request_delete(self):
        self.delete_requested = True
        self.accept()

    def _save(self):
        name = self.tags_db.normalize_tag(self.name_edit.text())
        if not name:
            return
        if self.time_edit is not None:
            timestamp = self._parse_time_field()
            if timestamp is None:
                return
            self.result_timestamp = timestamp
        else:
            self.result_timestamp = None
        self.result_name = name
        self.result_score = self._score
        self.accept()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


def edit_tag_entry(parent, tags_db, current_file, name, timestamp_sec, score,
                   on_show_timestamp=None):
    """Edit one tag entry and apply the accepted action to the database.

    ``on_show_timestamp`` (called with the current time field, in seconds)
    drives the magnifier button for timestamp tags.

    Returns True when the database changed (rename/move, score or deletion)
    and the caller should refresh its views; False on cancel/no change.
    """
    score = int(score or 0)
    dialog = _TagEditDialog(
        name, timestamp_sec, score, tags_db,
        on_show_timestamp=on_show_timestamp, parent=parent,
    )
    accepted = dialog.exec()
    delete_requested = dialog.delete_requested
    new_name = dialog.result_name
    new_timestamp = dialog.result_timestamp
    new_score = dialog.result_score
    # The form is short-lived - destroy it so it (and its autocomplete
    # popup) cannot pile up while the parent window stays open.
    dialog.deleteLater()

    if delete_requested:
        tags_db.remove_tag(name, current_file, timestamp_sec=timestamp_sec)
        return True
    if not accepted or new_name is None:
        return False

    changed = False
    score_delta = int(new_score) - score
    # Apply the pending score to the source entry before moving it, so a
    # rename/time change keeps the new score and a collision still keeps
    # the higher one (the usual merge rule).
    if score_delta:
        if tags_db.change_score(
                name, current_file, timestamp_sec, score_delta) is not None:
            changed = True
    if (new_name, new_timestamp) != (name, timestamp_sec):
        if tags_db.move_entry(
                name, current_file, timestamp_sec,
                new_name, new_timestamp) is not None:
            changed = True
    return changed
