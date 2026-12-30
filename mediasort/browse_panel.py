"""Non-modal Browse panel.

The panel is a separate tool window anchored to the left edge of the main
window's screen.  Its sections form an accordion: exactly one is expanded at
a time, clicking the expanded section does not collapse it, and the last
expanded section is remembered for the lifetime of the application.

Keyboard input belongs to the focused component first.  While the panel has
focus the main window does not run its media/navigation shortcuts; B (the
configured show_browse_panel action) hides the panel unless the focus is in a
text-entry widget, where the letter is typed normally.
"""
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSpinBox, QTabBar, QTextEdit, QVBoxLayout,
    QWidget,
)

from .folder_list import FolderListController
from .i18n import tr, tr_plural
from .key_utils import install_shortcuts, matches_any
from .tag_selector import TagSelectorComponent
from . import styles

BROWSE_PANEL_WIDTH = 400

# Order of the folder-list tabs above the list.  The controller uses the
# keys "relative", "favourites", "history".
_BROWSE_LIST_MODES = ("relative", "favourites", "history")
_BROWSE_LIST_LABELS = {
    "relative": "file_dialog.mode.relative",
    "favourites": "file_dialog.mode.favourites",
    "history": "file_dialog.mode.history",
}

_TEXT_ENTRY_TYPES = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


def _is_text_entry(widget):
    return isinstance(widget, _TEXT_ENTRY_TYPES)


@dataclass
class BrowsePanelState:
    """Snapshot of the panel's settings, passed to MainWindow on Apply."""

    folder_mode: str = "current"        # "current" | "any" | "browse"
    folder_path: str = ""
    include_subfolders: bool = False
    tags: tuple = ()
    tag_match: str = "or"               # "or" | "and"
    skip_images: bool = False
    skip_videos: bool = False
    score_filter: bool = False
    min_score: int = 0
    skip_not_selected: bool = False
    sort_by: str = "name"               # "name" | "size" | "score"
    jump_to_matching_timestamps: bool = True


class CollapsibleSection(QFrame):
    """One header + collapsible body.

    The actual exclusive behaviour (always exactly one section expanded) is
    enforced by the panel's QButtonGroup and _activate_section().
    """

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("browseSection")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.title = title
        self.summary = ""
        self._active = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QPushButton(self)
        self.header.setObjectName("browseSectionHeader")
        self.header.setCheckable(True)
        self.header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(self.header)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(10, 4, 10, 10)
        self.body_layout.setSpacing(6)
        layout.addWidget(self.body)
        self.body.setVisible(False)
        self._refresh_header()

    def _refresh_header(self):
        arrow = "\u25be" if self._active else "\u25b8"
        if self._active:
            text = self.title
            self.header.setToolTip("")
        else:
            text = (
                f"{self.title}: {self.summary}"
                if self.summary else self.title
            )
            self.header.setToolTip(text)
        self.header.setText(f"{arrow}  {text}")

    def set_summary(self, summary):
        self.summary = summary or ""
        self._refresh_header()

    def set_active(self, active):
        self._active = bool(active)
        self.header.setChecked(self._active)
        self.body.setVisible(self._active)
        self._refresh_header()


class BrowsePanel(QWidget):
    """The non-modal Browse panel window."""

    applyRequested = Signal(object)
    hideRequested = Signal()

    def __init__(self, settings, current_folder, tags_db, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tags_db = tags_db
        self._current_folder = str(Path(current_folder).resolve())
        self._folder_mode = "current"
        self._selection_count = 0
        self._jump_enabled_state = False
        self._sections = []
        self._active_index = -1
        self._filtered_widget_ids = set()

        self.setObjectName("browsePanel")
        self.setWindowTitle(tr("browse_panel.title"))
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_StyledBackground, True)
        # The panel background itself must not take focus: clicking a tag
        # suggestion popup would otherwise move focus off the tag field and
        # the suggestion box would hide before the click is handled.
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedWidth(BROWSE_PANEL_WIDTH)
        # Behave like a small utility window rather than a dialog.
        self.setStyleSheet(styles.DIALOG + "\n" + styles.BROWSE_PANEL)

        self._header_group = QButtonGroup(self)
        self._header_group.setExclusive(True)

        self._build_ui()
        self._install_key_filters()
        # Force Apply is window-wide, so it works from any focused control
        # (including the tag/path fields and the suggestion popup).  It is
        # the same file_dialog.confirm_action binding as Copy/Move.
        panel_context = Qt.WidgetWithChildrenShortcut
        self._force_apply_shortcuts = install_shortcuts(
            self,
            self.settings.get("file_dialog", default={}).get(
                "confirm_action", ["Ctrl+Return"]
            ),
            self._on_apply_clicked,
            context=panel_context,
        )
        nav_keys = self.settings.get("navigation_keys", default={})
        self._section_shortcuts = install_shortcuts(
            self,
            nav_keys.get("previous_section", ["Ctrl+Shift+Tab"]),
            self._previous_section,
            context=panel_context,
        ) + install_shortcuts(
            self,
            nav_keys.get("next_section", ["Ctrl+Tab"]),
            self._next_section,
            context=panel_context,
        )

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("browseSections")
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(self.scroll, 1)

        self.sections_content = QWidget(self.scroll)
        self.sections_content.setObjectName("browseSectionsContent")
        self.sections_content.setAttribute(Qt.WA_StyledBackground, True)
        self.sections_content.setAutoFillBackground(False)
        sections_layout = QVBoxLayout(self.sections_content)
        sections_layout.setContentsMargins(0, 0, 0, 0)
        sections_layout.setSpacing(0)
        self.scroll.setWidget(self.sections_content)

        self._folder_section = CollapsibleSection(
            tr("browse_panel.section.folder"), self
        )
        self._build_folder_content(self._folder_section.body_layout)
        self._tag_section = CollapsibleSection(
            tr("browse_panel.section.tag"), self
        )
        self._build_tag_content(self._tag_section.body_layout)
        self._filter_section = CollapsibleSection(
            tr("browse_panel.section.filter"), self
        )
        self._build_filter_content(self._filter_section.body_layout)
        self._sort_section = CollapsibleSection(
            tr("browse_panel.section.sort_by"), self
        )
        self._build_sort_content(self._sort_section.body_layout)

        self._sections = [
            self._folder_section, self._tag_section,
            self._filter_section, self._sort_section,
        ]
        for index, section in enumerate(self._sections):
            sections_layout.addWidget(section)
            self._header_group.addButton(section.header, index)
            section.header.clicked.connect(
                lambda _checked=False, i=index: self._activate_section(i)
            )
        sections_layout.addStretch(1)

        self._folder_section.set_summary(self._folder_summary())
        self._refresh_tag_summary()
        self._refresh_filter_summary()
        self._refresh_sort_summary()

        self._build_footer(outer)

        self._set_folder_mode("current")
        self._activate_section(0)

    def _build_folder_content(self, layout):
        # Current / Any / Browse are visual selectors only: nothing is
        # scanned and the media list is untouched until Apply.
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.folder_mode_group = QButtonGroup(self)
        self.folder_mode_group.setExclusive(True)
        self._folder_mode_buttons = {}
        for mode in ("current", "any", "browse"):
            button = QPushButton(self._folder_mode_label(mode), self)
            button.setObjectName("browseModeButton")
            button.setCheckable(True)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.folder_mode_group.addButton(button)
            button.clicked.connect(
                lambda _checked=False, m=mode: self._on_folder_mode_clicked(m)
            )
            self._folder_mode_buttons[mode] = button
            row.addWidget(button, 1)
        layout.addLayout(row)

        # Browser (tabs, folder list, editable path) is visible only for
        # the Browse choice.
        self.browse_container = QWidget(self)
        browse_layout = QVBoxLayout(self.browse_container)
        browse_layout.setContentsMargins(0, 2, 0, 0)
        browse_layout.setSpacing(4)

        self.folder_tabs = QTabBar(self)
        self.folder_tabs.setObjectName("browseFolderTabs")
        self.folder_tabs.setDrawBase(False)
        self.folder_tabs.setExpanding(True)
        self.folder_tabs.setUsesScrollButtons(False)
        for mode in _BROWSE_LIST_MODES:
            self.folder_tabs.addTab(tr(_BROWSE_LIST_LABELS[mode]))
        browse_layout.addWidget(self.folder_tabs)

        self.folder_list = QListWidget(self)
        self.folder_list.setMinimumHeight(160)
        browse_layout.addWidget(self.folder_list, 1)

        self.location_edit = QLineEdit(self)
        self.location_edit.setPlaceholderText(
            tr("browse_dialog.folder_placeholder")
        )
        self.location_edit.setToolTip(tr("browse_dialog.folder_tooltip"))
        browse_layout.addWidget(self.location_edit)

        self.folder_mode_label = QLabel(self)
        self.folder_mode_label.hide()
        self.folder_list_ctrl = FolderListController(
            self.folder_list, self.folder_mode_label, self.settings,
            mode_label_key="browse_dialog.mode_label",
        )
        self.folder_list_ctrl.on_select = self._on_folder_selected
        # The panel starts in Relative mode; its mode is session state and
        # must not change the default mode of the file-operation dialogs.
        self.folder_list_ctrl.mode = "relative"
        self.folder_list_ctrl.set_context(self._current_folder)
        self.location_edit.setText(self._current_folder)
        self.folder_list_ctrl.reload()
        self._sync_folder_tabs("relative")
        self.folder_tabs.currentChanged.connect(self._on_folder_tab_changed)
        layout.addWidget(self.browse_container)
        self.browse_container.setVisible(False)

        self.include_subfolders_cb = QCheckBox(
            tr("browse_dialog.include_subfolders"), self
        )
        depth = self.settings.get("browse_subfolder_depth", default=1)
        self.include_subfolders_cb.setToolTip(
            tr_plural(
                "browse_dialog.include_subfolders_tooltip", depth, depth=depth
            )
        )
        self.include_subfolders_cb.setChecked(False)
        layout.addWidget(self.include_subfolders_cb)

    def _build_tag_content(self, layout):
        self.tag_selector = TagSelectorComponent(self.tags_db, self)
        self.tag_selector.changed.connect(self._on_tags_changed)
        layout.addWidget(self.tag_selector)

    def _tag_summary(self):
        tags = self.tag_selector.tags()
        if not tags:
            return tr("browse_panel.tag.any")
        summary = ", ".join(tags[:3])
        if len(tags) > 3:
            summary += " +"
        return summary

    def _refresh_tag_summary(self):
        self._tag_section.set_summary(self._tag_summary())

    def _on_tags_changed(self):
        self._refresh_tag_summary()
        self._update_filter_availability()
        self._update_sort_availability()

    def _build_filter_content(self, layout):
        self.skip_images_cb = QCheckBox(
            tr("browse_panel.filter.skip_images"), self
        )
        self.skip_videos_cb = QCheckBox(
            tr("browse_panel.filter.skip_videos"), self
        )
        self.skip_images_cb.toggled.connect(self._on_skip_images_toggled)
        self.skip_videos_cb.toggled.connect(self._on_skip_videos_toggled)
        layout.addWidget(self.skip_images_cb)
        layout.addWidget(self.skip_videos_cb)

        score_row = QHBoxLayout()
        score_row.setContentsMargins(0, 0, 0, 0)
        score_row.setSpacing(6)
        self.score_cb = QCheckBox(
            tr("browse_panel.filter.score_below"), self
        )
        self.score_spin = QSpinBox(self)
        self.score_spin.setRange(-99, 99)
        self.score_spin.setValue(0)
        self.score_spin.setFixedWidth(56)
        self.score_spin.setAlignment(Qt.AlignCenter)
        self.score_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.score_cb.toggled.connect(self._on_score_toggled)
        self.score_spin.valueChanged.connect(self._on_filter_value_changed)
        score_row.addWidget(self.score_cb)
        score_row.addWidget(self.score_spin)
        score_row.addStretch(1)
        layout.addLayout(score_row)

        self.skip_not_selected_cb = QCheckBox(
            tr("browse_panel.filter.skip_not_selected"), self
        )
        self.skip_not_selected_cb.toggled.connect(
            self._on_filter_value_changed
        )
        layout.addWidget(self.skip_not_selected_cb)
        self._update_filter_availability()

    def set_selection_count(self, count):
        """MainWindow reports how many files are selected in the main list."""
        try:
            self._selection_count = max(0, int(count))
        except (TypeError, ValueError):
            self._selection_count = 0
        self._update_filter_availability()

    def _on_skip_images_toggled(self, checked):
        if checked and self.skip_videos_cb.isChecked():
            self.skip_videos_cb.blockSignals(True)
            self.skip_videos_cb.setChecked(False)
            self.skip_videos_cb.blockSignals(False)
        self._refresh_filter_summary()

    def _on_skip_videos_toggled(self, checked):
        if checked and self.skip_images_cb.isChecked():
            self.skip_images_cb.blockSignals(True)
            self.skip_images_cb.setChecked(False)
            self.skip_images_cb.blockSignals(False)
        self._refresh_filter_summary()

    def _on_score_toggled(self, checked):
        self.score_spin.setEnabled(
            checked and bool(self.tag_selector.tags())
        )
        self._refresh_filter_summary()

    def _on_filter_value_changed(self, *_args):
        self._refresh_filter_summary()

    def _update_filter_availability(self):
        has_tags = bool(self.tag_selector.tags())
        self.score_cb.setEnabled(has_tags)
        if not has_tags and self.score_cb.isChecked():
            self.score_cb.setChecked(False)
        self.score_spin.setEnabled(has_tags and self.score_cb.isChecked())

        can_skip_not_selected = (
            self._folder_mode in ("current", "any")
            and self._selection_count > 0
        )
        self.skip_not_selected_cb.setEnabled(can_skip_not_selected)
        if not can_skip_not_selected and self.skip_not_selected_cb.isChecked():
            self.skip_not_selected_cb.setChecked(False)
        self._refresh_filter_summary()

    def _filter_summary(self):
        parts = []
        if self.skip_images_cb.isChecked():
            parts.append(tr("browse_panel.filter.summary.skip_images"))
        if self.skip_videos_cb.isChecked():
            parts.append(tr("browse_panel.filter.summary.skip_videos"))
        if self.score_cb.isChecked():
            parts.append(tr(
                "browse_panel.filter.summary.score_below",
                score=self.score_spin.value(),
            ))
        if self.skip_not_selected_cb.isChecked():
            parts.append(tr("browse_panel.filter.summary.not_selected"))
        if not parts:
            return tr("browse_panel.filter.none")
        return ", ".join(parts)

    def _refresh_filter_summary(self):
        self._filter_section.set_summary(self._filter_summary())

    def _build_sort_content(self, layout):
        self.sort_group = QButtonGroup(self)
        self.sort_group.setExclusive(True)
        self.sort_name_rb = QRadioButton(
            tr("browse_panel.sort.name"), self
        )
        self.sort_size_rb = QRadioButton(
            tr("browse_panel.sort.size"), self
        )
        self.sort_score_rb = QRadioButton(
            tr("browse_panel.sort.score"), self
        )
        self.sort_name_rb.setChecked(True)
        for radio in (self.sort_name_rb, self.sort_size_rb,
                      self.sort_score_rb):
            self.sort_group.addButton(radio)
            radio.toggled.connect(self._on_sort_toggled)
            layout.addWidget(radio)

        self.jump_cb = QCheckBox(
            tr("browse_panel.sort.jump_to_matching_timestamps"), self
        )
        layout.addWidget(self.jump_cb)
        self._update_sort_availability()

    def _sort_by(self):
        if self.sort_size_rb.isChecked():
            return "size"
        if self.sort_score_rb.isChecked() and self.sort_score_rb.isEnabled():
            return "score"
        return "name"

    def _on_sort_toggled(self, checked):
        if checked:
            self._refresh_sort_summary()

    def _refresh_sort_summary(self):
        self._sort_section.set_summary(
            tr(f"browse_panel.sort.{self._sort_by()}")
        )

    def _update_sort_availability(self):
        has_tags = bool(self.tag_selector.tags())
        self.sort_score_rb.setEnabled(has_tags)
        if not has_tags and self.sort_score_rb.isChecked():
            self.sort_name_rb.setChecked(True)

        self.jump_cb.setEnabled(has_tags)
        if has_tags and not self._jump_enabled_state:
            # Default: the first time tags make Jump available, it is on.
            self.jump_cb.setChecked(True)
        elif not has_tags and self.jump_cb.isChecked():
            self.jump_cb.setChecked(False)
        self._jump_enabled_state = has_tags
        self._refresh_sort_summary()

    def _build_footer(self, outer):
        footer = QFrame(self)
        footer.setObjectName("browseFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 8, 10, 10)
        footer_layout.setSpacing(8)

        self.apply_btn = QPushButton(tr("browse_panel.apply"), footer)
        self.apply_btn.setObjectName("browseApplyButton")
        self.apply_btn.setStyleSheet(styles.PRIMARY_BUTTON)
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        footer_layout.addWidget(self.apply_btn, 1)

        self.hide_btn = QPushButton(tr("browse_panel.hide"), footer)
        self.hide_btn.setObjectName("browseHideButton")
        self.hide_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.hide_btn.clicked.connect(self.hideRequested.emit)
        footer_layout.addWidget(self.hide_btn, 1)

        outer.addWidget(footer)

    # ------------------------------------------------------------------
    # Section / accordion state
    # ------------------------------------------------------------------
    def _activate_section(self, index):
        # Clicking the already expanded header must be a no-op; calling
        # this directly with the same index also keeps it open.
        if index == self._active_index:
            self._sections[index].set_active(True)
            return
        self._active_index = index
        for i, section in enumerate(self._sections):
            section.set_active(i == index)
        if self.isVisible():
            self.focus_active_section()

    def _step_section(self, delta):
        if len(self._sections) <= 1:
            return
        target = (self._active_index + delta) % len(self._sections)
        self._activate_section(target)

    def _previous_section(self):
        self._step_section(-1)

    def _next_section(self):
        self._step_section(1)

    def focus_active_section(self):
        """Put focus on the active section's primary control.

        Folder -> the selected Current/Any/Browse button, Tag -> the tag
        input, Filter/Sort -> the section header (their controls are still
        placeholders).
        """
        if not (0 <= self._active_index < len(self._sections)):
            return
        if self._active_index == 0:
            button = self._folder_mode_buttons.get(self._folder_mode)
            if button is not None:
                button.setFocus(Qt.OtherFocusReason)
            return
        if self._active_index == 1:
            self.tag_selector.focus_input()
            return
        if self._active_index == 2:
            self.skip_images_cb.setFocus(Qt.OtherFocusReason)
            return
        if self._active_index == 3:
            # Focus only - the current sort choice must not change just
            # because the section was opened.
            self.sort_name_rb.setFocus(Qt.OtherFocusReason)
            return
        self._sections[self._active_index].header.setFocus(
            Qt.OtherFocusReason
        )

    @property
    def active_section_index(self):
        return self._active_index

    # ------------------------------------------------------------------
    # Folder section
    # ------------------------------------------------------------------
    def _folder_mode_label(self, mode):
        return tr(f"browse_panel.folder.{mode}")

    def _folder_summary(self):
        return self._folder_mode_label(self._folder_mode)

    def _refresh_folder_summary(self):
        self._folder_section.set_summary(self._folder_summary())

    def _set_folder_mode(self, mode):
        if mode not in ("current", "any", "browse"):
            return
        self._folder_mode = mode
        for name, button in self._folder_mode_buttons.items():
            button.setChecked(name == mode)
        self.browse_container.setVisible(mode == "browse")
        self.include_subfolders_cb.setVisible(mode in ("current", "browse"))
        self._refresh_folder_summary()
        self._update_filter_availability()

    def _on_folder_mode_clicked(self, mode):
        self._set_folder_mode(mode)
        if mode == "browse":
            # Browsing is immediately followed by working with the list.
            self.folder_list.setFocus(Qt.OtherFocusReason)

    def _sync_folder_tabs(self, mode):
        try:
            index = _BROWSE_LIST_MODES.index(mode)
        except ValueError:
            return
        self.folder_tabs.blockSignals(True)
        self.folder_tabs.setCurrentIndex(index)
        self.folder_tabs.blockSignals(False)

    def _on_folder_tab_changed(self, index):
        if 0 <= index < len(_BROWSE_LIST_MODES):
            self._set_folder_list_mode(_BROWSE_LIST_MODES[index])

    def _set_folder_list_mode(self, mode):
        if self.folder_list_ctrl.mode != mode:
            self.folder_list_ctrl.set_mode(mode, persist=False)
        self._sync_folder_tabs(mode)

    def _step_folder_list_mode(self, delta):
        """Move one step through Relative/Favourites/History (no wrapping)."""
        try:
            index = _BROWSE_LIST_MODES.index(self.folder_list_ctrl.mode)
        except ValueError:
            return
        new_index = index + delta
        if 0 <= new_index < len(_BROWSE_LIST_MODES):
            self._set_folder_list_mode(_BROWSE_LIST_MODES[new_index])

    def _on_folder_selected(self, path):
        if path:
            self.location_edit.setText(path)

    def _toggle_favourite(self):
        item = self.folder_list.currentItem()
        if item is None:
            path = self.location_edit.text().strip()
        else:
            path = item.data(Qt.UserRole) or ""
        if not path:
            return
        path = str(Path(path).expanduser())
        if self.settings.is_favourite(path):
            self.settings.remove_favourite(path)
        else:
            self.settings.add_favourite(path)
        self.folder_list_ctrl.reload(select_path=path)

    def set_current_folder(self, folder):
        """Update the folder-list context, e.g. after Apply adopted a
        Browse folder.  The field is authoritative for the selected path."""
        self._current_folder = str(Path(folder).resolve())
        self.folder_list_ctrl.set_context(self._current_folder)
        if self.folder_list_ctrl.mode == "relative":
            self.folder_list_ctrl.reload()

    # ------------------------------------------------------------------
    # Keyboard handling
    # ------------------------------------------------------------------
    def _install_key_filters(self):
        self._install_key_filter(self)
        for widget in self.findChildren(QWidget):
            self._install_key_filter(widget)

    def _install_key_filter(self, widget):
        widget_id = id(widget)
        if widget_id in self._filtered_widget_ids:
            return
        widget.installEventFilter(self)
        self._filtered_widget_ids.add(widget_id)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            # While editing text, let the field own the keyboard.  B then
            # types a normal letter instead of hiding the panel.
            if not _is_text_entry(obj):
                if self._is_panel_toggle_key(event):
                    self.hideRequested.emit()
                    event.accept()
                    return True
                if self._is_panel_cancel_key(event):
                    self.hideRequested.emit()
                    event.accept()
                    return True
                if (self._active_index == 1
                        and self._is_edit_location_key(event)):
                    self.tag_selector.focus_input(select_all=True)
                    event.accept()
                    return True
                if self._is_folder_list_target(obj):
                    if self._handle_folder_list_key(event):
                        event.accept()
                        return True
        return super().eventFilter(obj, event)

    def _is_panel_toggle_key(self, event):
        nav_keys = self.settings.get("navigation_keys", default={})
        triggers = nav_keys.get("show_browse_panel", ["B"])
        return matches_any(event, triggers)

    def _is_panel_cancel_key(self, event):
        file_keys = self.settings.get("file_dialog", default={})
        return matches_any(event, file_keys.get("cancel", ["Escape"]))

    def _is_edit_location_key(self, event):
        file_keys = self.settings.get("file_dialog", default={})
        return matches_any(event, file_keys.get("edit_location", ["F2"]))

    def keyPressEvent(self, event):
        # Text fields let their own focused handlers (and the tag
        # suggestions) consume keys first.  Anything that reaches the
        # panel can still act on:
        #   * F2 (the edit-location binding) when Tag is the active section,
        #   * the cancel binding, which hides the panel.
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            if self._is_panel_cancel_key(event):
                self.hideRequested.emit()
                event.accept()
                return
            if (self._active_index == 1
                    and self._is_edit_location_key(event)):
                self.tag_selector.focus_input(select_all=True)
                event.accept()
                return
        super().keyPressEvent(event)

    def _is_folder_list_target(self, obj):
        return obj is self.folder_list or obj is self.folder_list.viewport()

    def _handle_folder_list_key(self, event):
        if not self.folder_list_ctrl:
            return False
        file_keys = self.settings.get("file_dialog", default={})

        if matches_any(event, file_keys.get("mode_relative", ["R"])):
            self._set_folder_list_mode("relative")
            return True
        if matches_any(event, file_keys.get("mode_history", ["H"])):
            self._set_folder_list_mode("history")
            return True
        if matches_any(event, file_keys.get("mode_favourites", ["F"])):
            self._set_folder_list_mode("favourites")
            return True
        if matches_any(event, file_keys.get("toggle_favourite", ["Ctrl+D"])):
            self._toggle_favourite()
            return True
        if self._is_edit_location_key(event):
            self.location_edit.setFocus()
            self.location_edit.selectAll()
            return True

        # The tabs run Relative -> Favourites -> History left to right.
        # Left/Right switch between them; Up/Down keep moving in the list.
        if matches_any(event, "Left"):
            self._step_folder_list_mode(-1)
            return True
        if matches_any(event, "Right"):
            self._step_folder_list_mode(1)
            return True

        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self.folder_list_ctrl.navigate():
                return True
        elif key == Qt.Key_Backspace:
            if self.folder_list_ctrl.go_up(
                    self.location_edit.text().strip()):
                return True
        return False

    # ------------------------------------------------------------------
    # Apply / Hide
    # ------------------------------------------------------------------
    def state(self):
        return BrowsePanelState(
            folder_mode=self._folder_mode,
            folder_path=(
                self.location_edit.text().strip()
                if self._folder_mode == "browse" else ""
            ),
            include_subfolders=self.include_subfolders_cb.isChecked(),
            tags=tuple(self.tag_selector.tags()),
            tag_match=self.tag_selector.match_mode(),
            skip_images=self.skip_images_cb.isChecked(),
            skip_videos=self.skip_videos_cb.isChecked(),
            score_filter=(
                self.score_cb.isChecked() and bool(self.tag_selector.tags())
            ),
            min_score=self.score_spin.value(),
            skip_not_selected=self.skip_not_selected_cb.isChecked(),
            sort_by=self._sort_by(),
            jump_to_matching_timestamps=(
                bool(self.tag_selector.tags())
                and self.jump_cb.isChecked()
            ),
        )

    def _on_apply_clicked(self):
        self.applyRequested.emit(self.state())
