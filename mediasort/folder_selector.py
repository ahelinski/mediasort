"""Reusable folder selector (Relative / Favourites / History).

The component bundles the three mode tabs, the folder list and the editable
path.  It is used in the Copy/Move dialog and in the Browse panel; the
Browse-only Current/Any/Browse buttons and the "Include subfolders" checkbox
stay in the host.

Keyboard shortcuts (handled while the folder list has focus):

* the configured ``file_dialog`` mode bindings (``R`` / ``H`` / ``F`` by
  default) and ``Ctrl+D`` for favourites,
* ``F2`` (``edit_location``) focuses the path field and selects its text,
* ``Left`` / ``Right`` cycle through the tabs without wrapping,
* ``Enter`` descends into the selected subfolder (or up via ``...``) in
  Relative mode; otherwise it emits ``enterPressed`` so the host can run its
  default action,
* ``Backspace`` goes one level up in Relative mode.

``handle_key(..., include_navigation=False)`` applies only the configured
folder bindings, without the list navigation keys; the Copy/Move dialog uses
it to preserve its historical window-wide folder shortcuts.
"""
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QLineEdit, QListWidget, QTabBar, QVBoxLayout, QWidget,
)

from . import styles
from .folder_list import FolderListController
from .i18n import tr
from .key_utils import matches_any

_MODES = ("relative", "favourites", "history")
_MODE_LABEL_KEYS = {
    "relative": "file_dialog.mode.relative",
    "favourites": "file_dialog.mode.favourites",
    "history": "file_dialog.mode.history",
}


class FolderSelectorComponent(QWidget):
    """Tabs + folder list + path field with shared folder navigation."""

    pathChanged = Signal(str)
    pathSubmitted = Signal()
    enterPressed = Signal()
    modeChanged = Signal(str)

    def __init__(self, settings, parent=None, *, persist_mode=True,
                 initial_mode=None, location_placeholder="",
                 location_tooltip=""):
        super().__init__(parent)
        self.settings = settings
        self._persist_mode = bool(persist_mode)

        self.setObjectName("folderSelector")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.tabs = QTabBar(self)
        self.tabs.setObjectName("folderSelectorTabs")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(True)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setStyleSheet(styles.FOLDER_SELECTOR)
        for mode in _MODES:
            self.tabs.addTab(tr(_MODE_LABEL_KEYS[mode]))
        layout.addWidget(self.tabs)

        self.list_widget = QListWidget(self)
        self.list_widget.setMinimumHeight(160)
        layout.addWidget(self.list_widget, 1)

        self.location_edit = QLineEdit(self)
        if location_placeholder:
            self.location_edit.setPlaceholderText(location_placeholder)
        if location_tooltip:
            self.location_edit.setToolTip(location_tooltip)
        layout.addWidget(self.location_edit)

        self.folder_list_ctrl = FolderListController(
            self.list_widget, settings
        )
        if initial_mode in _MODES:
            # Browse overrides the saved dialog mode without persisting it.
            self.folder_list_ctrl.mode = initial_mode
        self.folder_list_ctrl.on_select = self._on_folder_selected

        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.location_edit.textChanged.connect(self.pathChanged.emit)
        self.location_edit.returnPressed.connect(self.pathSubmitted.emit)
        self._sync_tabs()

        self.list_widget.installEventFilter(self)
        self.list_widget.viewport().installEventFilter(self)

    # -- context / state -------------------------------------------------
    def set_context(self, current_folder):
        self.folder_list_ctrl.set_context(current_folder)

    def reload(self, select_path=None, auto_select=True):
        self.folder_list_ctrl.reload(
            select_path=select_path, auto_select=auto_select
        )
        self._sync_tabs()

    def path(self):
        return self.location_edit.text().strip()

    def set_path(self, path):
        self.location_edit.setText(path or "")

    def mode(self):
        return self.folder_list_ctrl.mode

    def focus_list(self):
        self.list_widget.setFocus(Qt.OtherFocusReason)

    def focus_location_edit(self, select_all=True):
        self.location_edit.setFocus(Qt.OtherFocusReason)
        if select_all:
            self.location_edit.selectAll()

    # -- the configured folder shortcuts --------------------------------
    def handle_key(self, event, include_navigation=True):
        """Handle a folder-selector key press.

        Returns True when the event was consumed.  ``include_navigation``
        controls Enter/Backspace and Left/Right; the Copy/Move dialog calls
        this with False when focus is outside the selector so that the old
        window-wide R/H/F, Ctrl+D and F2 bindings keep working.
        """
        if not (event.type() == QEvent.KeyPress
                and isinstance(event, QKeyEvent)):
            return False

        file_keys = self.settings.get("file_dialog", default={})
        if matches_any(event, file_keys.get("mode_relative", ["R"])):
            self._change_mode("relative")
            return True
        if matches_any(event, file_keys.get("mode_history", ["H"])):
            self._change_mode("history")
            return True
        if matches_any(event, file_keys.get("mode_favourites", ["F"])):
            self._change_mode("favourites")
            return True
        if matches_any(event, file_keys.get("toggle_favourite", ["Ctrl+D"])):
            self.toggle_favourite()
            return True
        if matches_any(event, file_keys.get("edit_location", ["F2"])):
            self.focus_location_edit(select_all=True)
            return True

        if not include_navigation:
            return False

        # Tabs run Relative -> Favourites -> History left to right.
        if matches_any(event, "Left"):
            self.step_mode(-1)
            return True
        if matches_any(event, "Right"):
            self.step_mode(1)
            return True

        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if (self.folder_list_ctrl.mode == "relative"
                    and self.folder_list_ctrl.navigate()):
                return True
            # Not navigation: let the host run its default action (Copy,
            # Move) while keeping the event away from the list widget.
            self.enterPressed.emit()
            return True
        if key == Qt.Key_Backspace:
            return self.folder_list_ctrl.go_up(self.path())
        return False

    def toggle_favourite(self):
        path = self.path()
        if not path:
            return
        path = str(Path(path).expanduser())
        if self.settings.is_favourite(path):
            self.settings.remove_favourite(path)
        else:
            self.settings.add_favourite(path)
        self.folder_list_ctrl.reload(select_path=path)

    # -- mode handling ---------------------------------------------------
    def step_mode(self, delta):
        try:
            index = _MODES.index(self.folder_list_ctrl.mode)
        except ValueError:
            return
        index += delta
        if 0 <= index < len(_MODES):
            self._change_mode(_MODES[index])

    def _change_mode(self, mode):
        if mode not in _MODES:
            return
        if mode == self.folder_list_ctrl.mode:
            self._sync_tabs()
            return
        self.folder_list_ctrl.set_mode(
            mode, persist=self._persist_mode
        )
        self._sync_tabs()
        self.modeChanged.emit(mode)

    def _on_tab_changed(self, index):
        if 0 <= index < len(_MODES):
            self._change_mode(_MODES[index])

    def _sync_tabs(self, mode=None):
        try:
            index = _MODES.index(mode or self.folder_list_ctrl.mode)
        except ValueError:
            return
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)

    # -- events ----------------------------------------------------------
    def is_folder_list_target(self, obj):
        return obj is self.list_widget or obj is self.list_widget.viewport()

    def _on_folder_selected(self, path):
        if path:
            self.location_edit.setText(path)

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.KeyPress
                and isinstance(event, QKeyEvent)
                and self.is_folder_list_target(obj)):
            if self.handle_key(event):
                event.accept()
                return True
        return super().eventFilter(obj, event)
