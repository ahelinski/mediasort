"""Keyboard-shortcuts reference window (default key: F1).

The window lists the effective bindings from settings.json together with
the built-in defaults that fill any action missing from the file, the
quick-tag and quick-timestamp keys, and the fixed keyboard shortcuts
handled directly by the dialogs.  The source column tells the user whether
a row comes from the settings file, from the application defaults, or is
built into the code.
The settings-file path is a link: clicking it opens the file in the system's
default editor/associated application.
"""
import html
import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QFrame,
)

from .config import DEFAULT_SETTINGS, quick_timestamps_map
from .i18n import tr
from .key_utils import shortcut_label
from . import styles


_SOURCE_FILE = "file"
_SOURCE_DEFAULT = "default"
_SOURCE_BUILTIN = "builtin"

_NAV_ACTIONS = (
    "quit", "next", "prev",
    "next_section", "previous_section",
    "show_copy_dialog", "show_move_dialog",
    "show_browse_panel", "show_tag_explorer_panel",
    "toggle_select", "trash_file", "toggle_filter",
    "show_tag_selected_dialog", "show_manage_tags_dialog",
    "show_manage_all_tags_dialog", "show_browse_tag_dialog",
    "show_db_management_dialog", "show_shortcuts",
)

_VIDEO_ACTIONS = (
    "small_seek_forward", "small_seek_backward",
    "seek_forward", "seek_backward",
    "big_seek_forward", "big_seek_backward",
    "toggle_pause", "next_timestamp_tag", "prev_timestamp_tag",
    "set_cut_start", "set_cut_end", "show_cut_dialog",
)

# Which step interval belongs to which seek action (the value is shown in
# the action label, so it always reflects the current settings).
_VIDEO_SECONDS = {
    "small_seek_forward": "seek_small_seconds",
    "small_seek_backward": "seek_small_seconds",
    "seek_forward": "seek_seconds",
    "seek_backward": "seek_seconds",
    "big_seek_forward": "seek_big_seconds",
    "big_seek_backward": "seek_big_seconds",
}

_FILE_ACTIONS = (
    "copy", "move", "confirm_action",
    "mode_relative", "mode_history", "mode_favourites",
    "toggle_favourite", "edit_location", "cancel",
    "invert_selection", "select_all",
)

# Fixed shortcuts handled directly in dialog code.  The second item is the
# key shown in the "Shortcuts" column.
_BUILTIN_ACTIONS = (
    ("folder_selector_enter", "Enter"),
    ("folder_selector_tabs", "Left / Right"),
    ("folder_selector_back", "Backspace"),
    ("tag_explorer_modes", "Left / Right"),
    ("tag_edit_save", "Enter"),
    ("tag_edit_cancel", "Esc"),
    ("file_info_tag", "Enter"),
    ("file_info_timestamp", "Shift+Enter"),
    ("file_info_hide", "Esc"),
    ("tag_assign_enter", "Enter"),
    ("tag_assign_cancel", "Esc"),
    ("tag_browse_enter", "Enter"),
    ("tag_browse_cancel", "Esc"),
    ("manage_all_add", "Enter"),
    ("manage_all_merge", "Enter"),
    ("manage_all_close", "Esc"),
    ("db_close", "Esc"),
    ("suggestions_step", "Down / Up"),
    ("suggestions_confirm", "Enter"),
    ("suggestions_hide", "Esc"),
)


def _as_trigger_list(value):
    """Return the configured trigger(s) as a list, or [] when unbound."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return []


def format_triggers(value) -> str:
    """Format a trigger/list for display (all triggers, human-readable)."""
    labels = []
    for trigger in _as_trigger_list(value):
        label = shortcut_label([trigger])
        if label:
            labels.append(label)
    if not labels:
        return tr("shortcuts_dialog.unbound")
    return ", ".join(labels)


def _settings_path(settings) -> str:
    """Absolute path of the settings file currently loaded by the app."""
    path = getattr(settings, "path", None)
    if not path:
        return ""
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(path)


def _read_raw_settings(settings):
    """The settings file as actually written on disk, or None.

    Used only to label the Source column: actions missing from the file
    are still shown because the application fills them from its defaults.
    """
    path = getattr(settings, "path", None)
    if not path:
        return None
    try:
        with open(Path(path), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _source_for(raw, section_name, action) -> str:
    section = raw.get(section_name) if isinstance(raw, dict) else None
    if isinstance(section, dict) and action in section:
        return _SOURCE_FILE
    return _SOURCE_DEFAULT


def _effective_section(settings, section_name):
    """The merged effective section and its built-in defaults."""
    data = getattr(settings, "data", None)
    value = data.get(section_name) if isinstance(data, dict) else None
    if not isinstance(value, dict):
        value = {}
    defaults = DEFAULT_SETTINGS.get(section_name, {})
    if not isinstance(defaults, dict):
        defaults = {}
    return value, defaults


def _section(title_key, note_key, rows):
    return {
        "title": tr(title_key),
        "note": tr(note_key),
        "rows": rows,
    }


def shortcut_sections(settings):
    """Build all displayed sections.

    Each section is ``{"title", "note", "rows"}``; a row is
    ``(action_label, formatted_keys, source_code)`` where source_code is
    "file", "default" or "builtin".
    """
    raw = _read_raw_settings(settings)
    sections = []

    # -- Main window (navigation_keys) ---------------------------------
    effective, defaults = _effective_section(settings, "navigation_keys")
    rows = []
    for action in _NAV_ACTIONS:
        value = effective.get(action, defaults.get(action))
        rows.append((
            tr(f"shortcuts_dialog.nav.{action}"),
            format_triggers(value),
            _source_for(raw, "navigation_keys", action),
        ))
    sections.append(_section(
        "shortcuts_dialog.section.navigation",
        "shortcuts_dialog.note.navigation",
        rows,
    ))

    # -- Video (video_keys) --------------------------------------------
    effective, defaults = _effective_section(settings, "video_keys")
    rows = []
    for action in _VIDEO_ACTIONS:
        value = effective.get(action, defaults.get(action))
        kwargs = {}
        seconds_key = _VIDEO_SECONDS.get(action)
        if seconds_key:
            kwargs["seconds"] = effective.get(
                seconds_key, defaults.get(seconds_key, "")
            )
        rows.append((
            tr(f"shortcuts_dialog.video.{action}", **kwargs),
            format_triggers(value),
            _source_for(raw, "video_keys", action),
        ))
    sections.append(_section(
        "shortcuts_dialog.section.video",
        "shortcuts_dialog.note.video",
        rows,
    ))

    # -- File dialogs (file_dialog) ------------------------------------
    effective, defaults = _effective_section(settings, "file_dialog")
    rows = []
    for action in _FILE_ACTIONS:
        value = effective.get(action, defaults.get(action))
        rows.append((
            tr(f"shortcuts_dialog.file.{action}"),
            format_triggers(value),
            _source_for(raw, "file_dialog", action),
        ))
    sections.append(_section(
        "shortcuts_dialog.section.file_dialog",
        "shortcuts_dialog.note.file_dialog",
        rows,
    ))

    # -- Quick tags ----------------------------------------------------
    effective, defaults = _effective_section(settings, "quick_tags")
    sections.append(_section(
        "shortcuts_dialog.section.quick_tags",
        "shortcuts_dialog.note.quick_tags",
        _quick_tag_rows(raw, effective, defaults),
    ))

    # -- Quick timestamps ----------------------------------------------
    sections.append(_section(
        "shortcuts_dialog.section.quick_timestamps",
        "shortcuts_dialog.note.quick_timestamps",
        _quick_timestamp_rows(settings),
    ))

    # -- Built-in dialog shortcuts -------------------------------------
    rows = [
        (
            tr(f"shortcuts_dialog.builtin.{action}"),
            keys,
            _SOURCE_BUILTIN,
        )
        for action, keys in _BUILTIN_ACTIONS
    ]
    sections.append(_section(
        "shortcuts_dialog.section.builtin",
        "shortcuts_dialog.note.builtin",
        rows,
    ))

    return sections


def _quick_tag_rows(raw, effective, defaults):
    quick = effective if effective else defaults
    raw_quick = raw.get("quick_tags") if isinstance(raw, dict) else None
    rows = []
    for key, tag in quick.items():
        source = (
            _SOURCE_FILE
            if isinstance(raw_quick, dict) and key in raw_quick
            else _SOURCE_DEFAULT
        )
        rows.append((
            tr("shortcuts_dialog.quick_tag", tag=str(tag)),
            format_triggers(str(key)),
            source,
        ))
    if not rows:
        rows.append((tr("shortcuts_dialog.quick_tags_none"), "", ""))
    return rows


def _quick_timestamp_rows(settings):
    quick, key_name = quick_timestamps_map(settings)
    raw = _read_raw_settings(settings)
    raw_quick = raw.get(key_name) if isinstance(raw, dict) else None
    rows = []
    for key, tag in quick.items():
        source = (
            _SOURCE_FILE
            if isinstance(raw_quick, dict) and key in raw_quick
            else _SOURCE_DEFAULT
        )
        rows.append((
            tr("shortcuts_dialog.quick_timestamp", tag=str(tag)),
            format_triggers(str(key)),
            source,
        ))
    if not rows:
        rows.append((tr("shortcuts_dialog.quick_timestamps_none"), "", ""))
    return rows


class ShortcutsDialog(QDialog):
    """Scrollable reference of the current keyboard shortcuts."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.sections = shortcut_sections(settings)
        self.setWindowTitle(tr("shortcuts_dialog.title"))
        self.setStyleSheet(styles.DIALOG)
        self._build_ui()
        self._fit_to_screen()

    def _settings_path(self):
        return _settings_path(self.settings)

    def _settings_link_text(self):
        """The settings-file line with the path rendered as a link."""
        path = self._settings_path()
        url = QUrl.fromLocalFile(path).toString(QUrl.FullyEncoded)
        link = (
            f'<a href="{html.escape(url, quote=True)}" '
            f'style="color: {styles.COLOR_HOVER}; text-decoration: underline;">'
            f'{html.escape(path)}</a>'
        )
        return tr("shortcuts_dialog.settings_file", path=link)

    def _open_settings_link(self, _url=None):
        """Open settings.json in the system's default editor/application.

        QDesktopServices delegates to the OS default handler (the Windows
        file association or xdg-open on Linux), so the same code path works
        on both platforms.
        """
        path = self._settings_path()
        if (not path or not Path(path).is_file()
                or not QDesktopServices.openUrl(QUrl.fromLocalFile(path))):
            QMessageBox.warning(
                self,
                tr("common.error_title"),
                tr("shortcuts_dialog.open_settings_error", path=path),
            )

    def _on_settings_link_hovered(self, link):
        self.path_label.setCursor(
            Qt.PointingHandCursor if link else Qt.ArrowCursor
        )

    def _source_text(self, source):
        if not source:
            return ""
        return tr(f"shortcuts_dialog.source.{source}")

    def _cell(self, text, style=None):
        label = QLabel(text, self)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        if style:
            label.setStyleSheet(style)
        return label

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        heading = QLabel(tr("shortcuts_dialog.heading"), self)
        heading.setStyleSheet(styles.SHORTCUTS_HEADING)
        layout.addWidget(heading)

        self.path_label = QLabel(self)
        self.path_label.setObjectName("shortcutsPath")
        self.path_label.setStyleSheet(styles.INFO)
        self.path_label.setTextFormat(Qt.RichText)
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.path_label.setOpenExternalLinks(False)
        self.path_label.setToolTip(tr("shortcuts_dialog.settings_file_tooltip"))
        self.path_label.linkActivated.connect(self._open_settings_link)
        self.path_label.linkHovered.connect(self._on_settings_link_hovered)
        self.path_label.setText(self._settings_link_text())
        layout.addWidget(self.path_label)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("shortcutsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(styles.SHORTCUTS_SCROLL)

        content = QWidget()
        content.setObjectName("shortcutsContent")
        grid = QGridLayout(content)
        grid.setContentsMargins(10, 8, 10, 10)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 4)
        grid.setColumnStretch(2, 1)

        row = 0
        headers = (
            "shortcuts_dialog.column_action",
            "shortcuts_dialog.column_keys",
            "shortcuts_dialog.column_source",
        )
        for column, key in enumerate(headers):
            label = QLabel(tr(key), content)
            label.setStyleSheet(styles.SHORTCUTS_COLUMN_HEADER)
            grid.addWidget(label, row, column)
        row += 1

        for section in self.sections:
            grid.setRowMinimumHeight(row, 12)
            row += 1
            title = QLabel(section["title"], content)
            title.setStyleSheet(styles.SHORTCUTS_SECTION)
            title.setTextFormat(Qt.PlainText)
            grid.addWidget(title, row, 0, 1, 3)
            row += 1
            if section["note"]:
                note = QLabel(section["note"], content)
                note.setStyleSheet(styles.HINT)
                note.setTextFormat(Qt.PlainText)
                note.setWordWrap(True)
                note.setMinimumWidth(0)
                note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                grid.addWidget(note, row, 0, 1, 3)
                row += 1
            for action, keys, source in section["rows"]:
                action_label = self._cell(action)
                key_label = self._cell(keys, styles.SHORTCUTS_KEYS)
                source_label = QLabel(self._source_text(source), content)
                source_label.setStyleSheet(styles.HINT)
                source_label.setAlignment(Qt.AlignTop | Qt.AlignRight)
                grid.addWidget(action_label, row, 0)
                grid.addWidget(key_label, row, 1)
                grid.addWidget(source_label, row, 2)
                row += 1

        grid.setRowStretch(row, 1)
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll, 1)

        footer = QLabel(tr("shortcuts_dialog.footer"), self)
        footer.setStyleSheet(styles.HINT)
        footer.setTextFormat(Qt.PlainText)
        footer.setWordWrap(True)
        layout.addWidget(footer)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.close_btn = QPushButton(tr("shortcuts_dialog.close_btn"), self)
        self.close_btn.setStyleSheet(styles.SECONDARY_BUTTON)
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

    def _fit_to_screen(self):
        screen = self.screen()
        if screen is None:
            parent = self.parent()
            screen = parent.screen() if isinstance(parent, QWidget) else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        width, height = 920, 700
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, int(available.width() * 0.8))
            height = min(height, int(available.height() * 0.8))
        width = max(width, 520)
        height = max(height, 340)
        self.resize(width, height)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.accept()
            return
        super().keyPressEvent(event)
