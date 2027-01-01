"""Edit one tag: statistics, rename/merge and delete.

The name field is the shared :class:`TagSelectorComponent` in input-only
mode: typing a new name renames the tag, while picking an existing tag
merges the edited tag into it.  Both operations go through
``TagsDatabase.merge_tags``, so whole-file/timestamp entries, their
timestamps and their scores are preserved; coinciding entries keep the
higher score.  Deleting removes the tag, its whole subtree and all of its
entries after a confirmation.

The dialog performs the database change itself and exposes the outcome via
``changed`` / ``target_tag`` and ``deleted`` / ``deleted_tag`` so the Tag
Explorer panel can refresh and notify MainWindow.
"""
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QVBoxLayout,
)

from . import icons, styles
from .i18n import tr, tr_plural
from .tag_selector import TagSelectorComponent


class TagEditDialog(QDialog):
    def __init__(self, tags_db, tag_name, parent=None):
        super().__init__(parent)
        self.tags_db = tags_db
        self.tag_name = tag_name
        self.source_tag = tag_name
        self.target_tag = None
        self.changed = False          # True after a rename/merge
        self.deleted = False
        self.deleted_tag = None
        self._stats = self.tags_db.tag_stats(tag_name)

        self.setWindowTitle(tr("tag_edit.title"))
        self.resize(460, 340)
        self.setStyleSheet(styles.DIALOG)
        self._build_ui()
        self._update_save_enabled()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        heading = QLabel(self.tag_name, self)
        heading.setStyleSheet(styles.BOLD_LABEL)
        heading.setWordWrap(True)
        layout.addWidget(heading)

        stats_box = QGroupBox(tr("tag_edit.stats_group"), self)
        stats_layout = QFormLayout(stats_box)
        stats_layout.setContentsMargins(10, 8, 10, 10)
        stats_layout.setSpacing(4)
        self.files_value = QLabel(str(self._stats["files"]), stats_box)
        self.timestamps_value = QLabel(str(self._stats["timestamps"]), stats_box)
        self.last_value = QLabel(self._format_last_added(), stats_box)
        stats_layout.addRow(tr("tag_edit.files_label"), self.files_value)
        stats_layout.addRow(tr("tag_edit.timestamps_label"), self.timestamps_value)
        stats_layout.addRow(tr("tag_edit.last_added_label"), self.last_value)
        layout.addWidget(stats_box)

        name_box = QGroupBox(tr("tag_edit.name_group"), self)
        name_layout = QVBoxLayout(name_box)
        name_layout.setContentsMargins(10, 8, 10, 10)
        name_layout.setSpacing(4)
        hint = QLabel(tr("tag_edit.name_hint"), name_box)
        hint.setStyleSheet(styles.HINT)
        hint.setWordWrap(True)
        name_layout.addWidget(hint)

        # Input-only mode: the text is the new name (no selection list, no
        # Enter-to-add behaviour); suggestions just fill the field with an
        # existing tag path so it can be used as the merge target.
        self.name_selector = TagSelectorComponent(
            self.tags_db, name_box, input_only=True
        )
        self.name_selector.line_edit.setObjectName("tagEditName")
        self.name_selector.line_edit.setPlaceholderText(
            tr("tag_edit.name_placeholder")
        )
        self.name_selector.line_edit.setText(self.tag_name)
        self.name_selector.line_edit.textChanged.connect(
            self._update_save_enabled
        )
        self.name_selector.line_edit.returnPressed.connect(self._save)
        name_layout.addWidget(self.name_selector)
        layout.addWidget(name_box)

        layout.addStretch(1)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        self.delete_btn = QPushButton(self)
        self.delete_btn.setObjectName("tagEditDeleteButton")
        self.delete_btn.setIcon(icons.trash_icon())
        self.delete_btn.setIconSize(QSize(16, 16))
        self.delete_btn.setFlat(True)
        self.delete_btn.setFixedSize(28, 28)
        self.delete_btn.setCursor(Qt.PointingHandCursor)
        self.delete_btn.setToolTip(tr("tag_edit.delete_tooltip"))
        self.delete_btn.setStyleSheet(styles.ICON_BUTTON)
        self.delete_btn.clicked.connect(self._delete)
        button_row.addWidget(self.delete_btn)
        button_row.addStretch(1)

        self.cancel_btn = QPushButton(tr("tag_edit.cancel_btn"), self)
        self.cancel_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(self.cancel_btn)

        self.save_btn = QPushButton(tr("tag_edit.save_btn"), self)
        self.save_btn.setObjectName("tagEditSaveButton")
        self.save_btn.setStyleSheet(styles.PRIMARY_BUTTON)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        button_row.addWidget(self.save_btn)
        layout.addLayout(button_row)

    def showEvent(self, event):
        super().showEvent(event)
        self._center_on_screen()
        # Window-manager decorations (title bar, borders) may become known
        # only after the window is mapped; center once more then.
        QTimer.singleShot(0, self._center_on_screen)
        self.name_selector.focus_input(select_all=True)

    def _center_on_screen(self):
        """Center the edit dialog on the screen that contains its parent
        panel (not over the left-edge panel itself)."""
        parent = self.parentWidget()
        screen = parent.screen() if parent is not None else None
        if screen is None:
            screen = self.screen()
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    def _format_last_added(self):
        last = self._stats.get("last_assigned") or 0.0
        if not last:
            return tr("tag_edit.never")
        try:
            return datetime.fromtimestamp(float(last)).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        except (OSError, OverflowError, ValueError):
            return tr("tag_edit.never")

    def _update_save_enabled(self, *_args):
        name = self.tags_db.normalize_tag(
            self.name_selector.line_edit.text()
        )
        self.save_btn.setEnabled(bool(name))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _save(self):
        target = self.tags_db.normalize_tag(
            self.name_selector.line_edit.text()
        )
        if not target:
            return
        if self.tags_db.tag_key(target) == self.tags_db.tag_key(self.source_tag):
            # Unchanged name: nothing to rename.
            self.accept()
            return

        if self.tags_db.tag_exists(target):
            answer = QMessageBox.question(
                self,
                tr("tag_edit.merge_title"),
                tr(
                    "tag_edit.merge_confirm",
                    source=self.source_tag,
                    target=target,
                ),
                defaultButton=QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        try:
            stats = self.tags_db.merge_tags([self.source_tag], target)
        except Exception as e:
            # Details were already written to log.txt by the database layer.
            QMessageBox.critical(
                self, tr("common.error_title"),
                tr("tag_edit.rename_error", error=e),
            )
            return
        if stats is None:
            return
        self.changed = True
        self.target_tag = stats["target"]
        self.accept()

    def _delete(self):
        answer = QMessageBox.question(
            self,
            tr("tag_edit.delete_title"),
            tr_plural(
                "tag_edit.delete_confirm",
                self._stats["entries"],
                tag=self.source_tag,
            ),
            defaultButton=QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.tags_db.delete_tag(self.source_tag)
        except Exception as e:
            QMessageBox.critical(
                self, tr("common.error_title"),
                tr("tag_edit.delete_error", error=e),
            )
            return
        self.deleted = True
        self.deleted_tag = self.source_tag
        self.accept()
