"""Main application window for MediaSort."""
import os
from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow, QStackedWidget, QApplication, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QWidget, QMessageBox, QFrame,
)
from PySide6.QtCore import Qt, QEvent, QSize, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCursor, QFontMetrics, QKeyEvent, QMouseEvent, QWheelEvent,
)
from PySide6.QtMultimedia import QMediaPlayer

from .config import Settings, quick_timestamps_map
from .i18n import tr, tr_plural
from . import icons, styles
from .tag_hierarchy import (
    is_under as _tag_path_is_under,
    suffix_after as _tag_suffix_after,
)
from .key_utils import matches_any, matching_trigger
from .file_scanner import scan_media, kind_for_path
from .image_viewer import ImageViewer
from .video_viewer import VideoViewer
from .file_operation_dialog import FileOperationDialog
from .browse_panel import BROWSE_PANEL_WIDTH, BrowsePanel
from .tag_explorer_panel import (
    TAG_EXPLORER_PANEL_WIDTH, TagExplorerPanel,
)
from .file_info_panel import FILE_INFO_PANEL_WIDTH, FileInfoPanel
from .browse_query import (
    filter_media_items_by_tags, media_items_for_mode, sort_media_items,
    tag_scores_for_files, tag_timestamp_starts,
)
from .cut_dialog import CutDialog, format_time
from .tags_db import TagsDatabase
from .tag_assign_dialog import TagAssignDialog
from .tag_editor import edit_tag_entry
from .tag_browse_dialog import TagBrowseDialog
from .manage_tags_dialog import ManageTagsDialog
from .db_management_dialog import DbManagementDialog
from .shortcuts_dialog import ShortcutsDialog
from .trash_dialog import (
    TrashConfirmDialog, TRASH_CURRENT, TRASH_SELECTED, TRASH_UNSELECTED,
)
from .trash import move_to_trash


def _format_ms(ms):
    """Format a millisecond duration as mm:ss (minutes can exceed 2 digits)."""
    if ms is None or ms < 0:
        ms = 0
    total_seconds = int(ms) // 1000
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


# Default maximum number of timestamp-tag links shown overlaid on the
# video at once (overridable via the "max_visible_timestamp_tags"
# setting). The shown window follows the playback position - see
# _visible_timestamp_tags.
MAX_VISIBLE_TIMESTAMP_TAGS = 20

# Hover behaviour of the tag overlay. Only one tag at a time can show its
# action strip; the strip appears below the label after this show delay and
# is outside the row layout, so the labels never move. Once shown, the hover
# area is the bounding rectangle of the whole label plus all its buttons;
# leaving that rectangle hides the strip immediately. The poll timer catches
# pointer transitions where no label widget Enter/Leave event occurs.
HOVER_SHOW_DELAY_MS = 250
HOVER_ACTION_GAP_PX = 2
HOVER_POLL_MS = 30


def _visible_timestamp_tags(tags, current_second, limit=MAX_VISIBLE_TIMESTAMP_TAGS):
    """Pick which timestamp tags to display around the playback position.

    ``tags`` is the file's full list of (name, ts) timestamp tags sorted
    by ts (ascending); ``current_second`` is the integer playback second.

    Returns ``(visible, hidden_before, hidden_after)``:

    * ``visible`` - the (name, ts) tags to show, at most ``limit``;
    * ``hidden_before`` - True when some earlier tags were cut off;
    * ``hidden_after`` - True when some later tags were cut off.

    Selection rules (per spec):

    * All tags at the exact current second ("current" tags) are always
      kept together, in the middle of the window.
    * The remaining slots are split roughly evenly between the tags just
      before and just after the current group; the "after" side gets the
      extra slot when the split is uneven.
    * When one side has fewer tags than its share, the unused slots go to
      the other side - so with no tag at the very start of the video the
      first ``limit`` tags are shown, and with no tag at the very end the
      last ``limit`` tags are shown.
    """
    before = [t for t in tags if t[1] < current_second]
    group = [t for t in tags if t[1] == current_second]
    after = [t for t in tags if t[1] > current_second]

    remaining = limit - len(group)
    if remaining <= 0:
        return group[:limit], bool(before), bool(after)

    take_before = min(remaining // 2, len(before))
    take_after = min(remaining - remaining // 2, len(after))
    unused = remaining - take_before - take_after
    if unused > 0:
        if len(before) > take_before:
            take_before = min(len(before), take_before + unused)
        elif len(after) > take_after:
            take_after = min(len(after), take_after + unused)

    visible = before[len(before) - take_before:] + group + after[:take_after]
    return visible, take_before < len(before), take_after < len(after)


def _compute_skip_ranges(tags, skip_names, duration_ms):
    """Compute the video regions that playback must jump over automatically.

    ``tags`` is the file's complete list of timestamp tags as
    ``(name, second)`` pairs; ``skip_names`` the set of tag names that
    start a skipped region; ``duration_ms`` the video's length in
    milliseconds (used only for a region that runs to the end of the file).

    A region starts at a skip tag's second and ends at the next timestamp
    tag of the file - whatever its name - or at the end of the video when
    no later tag exists. Directly following skip tags extend the same
    region, so playback jumps once instead of stepping through each of
    them. A region whose end is not known yet (no later tag and no known
    duration) is left out; it appears once the duration is known.

    Returns an ascending list of ``(start_ms, end_ms)`` pairs (with
    ``start_ms < end_ms``), non-overlapping and with no contained ranges.
    Whole-file tags (timestamp ``None``) are ignored.
    """
    if not tags or not skip_names:
        return []
    timestamps = sorted({ts for _name, ts in tags if ts is not None})
    skip_seconds = {
        ts for name, ts in tags if ts is not None and name in skip_names
    }
    if not skip_seconds:
        return []

    ranges = []
    for start_sec in sorted(skip_seconds):
        end_sec = None
        for ts in timestamps:
            if ts <= start_sec:
                continue
            if ts in skip_seconds:
                continue  # another skip tag - the region simply goes on
            end_sec = ts
            break
        start_ms = start_sec * 1000
        if end_sec is not None:
            end_ms = end_sec * 1000
        elif duration_ms and duration_ms > 0:
            end_ms = duration_ms
        else:
            continue  # unknown end (still loading) - recomputed later
        if end_ms <= start_ms:
            continue
        if ranges and end_ms <= ranges[-1][1]:
            continue  # already covered by the region that started earlier
        ranges.append((start_ms, end_ms))
    return ranges


def _tag_file_sort_key(path):
    """Sort key used to order tag instances by file - the same order the
    folder browser uses (by file name, case-insensitively)."""
    return (os.path.basename(path).lower(), path)


_USE_BROWSE_TAG_FILTER = object()


def _pause_video_while_open(f):

    def wrapper(*args, **kwargs):
        self = args[0]
        is_video = self.current_kind() == "video"

        # if paused manually (we don't want to resume after closed)
        was_playing = False
        if is_video:
            was_playing = not self.video_viewer.is_paused()
            if was_playing:
                self.video_viewer.toggle_pause()
        #     current_ts = self.video_viewer.player.position() // 1000
        # else:
        #     current_ts = 0

        f(*args, **kwargs)

        if is_video and was_playing:
            self.video_viewer.toggle_pause()
        if is_video:
            self._update_timestamp_tags()

    return wrapper

class _HoverTagActions(QFrame):
    """The -/+/pencil strip shown below the hovered tag.

    It is parented to the main stack, outside the tag row layout, so
    showing it never changes the row geometry or moves a tag. MainWindow
    (``_position_chip_actions``) puts it below the label, right-aligned to
    the label's right edge; for a short label it extends left.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("hoverTagActions")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(styles.TAG_ACTION_BAR)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._layout = layout
        self.buttons = []
        self.hide()

    def add_button(self, button):
        self._layout.addWidget(button)
        self.buttons.append(button)

    def finish(self):
        self.adjustSize()


class _OverlayChip:
    """One tag label, its action strip and its identity for re-hovering."""

    __slots__ = ("button", "actions", "name", "timestamp_sec")

    def __init__(self, button, actions, name, timestamp_sec):
        self.button = button
        self.actions = actions
        self.name = name
        self.timestamp_sec = (
            int(timestamp_sec) if timestamp_sec is not None else None
        )


class _HoverScoreRow(QWidget):
    """One row of tag labels on the media overlay.

    The row contains only the tag labels (and an optional "+N" marker).
    The three action buttons of a tag live in a separate _HoverTagActions
    strip, which MainWindow positions below the active label. Showing or
    hiding the strip therefore never changes this row's width, height or
    label positions. The row only notifies MainWindow when the pointer
    enters, leaves or moves over its labels.
    """

    def __init__(self, on_hover=None, parent=None):
        super().__init__(parent)
        self._on_hover = on_hover
        self._chips = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._layout = layout
        self.setMouseTracking(True)

    def add_chip(self, chip, actions, name, timestamp_sec):
        """Add one tag label and remember its floating action strip."""
        self._layout.addWidget(chip)
        chip.setMouseTracking(True)
        chip.installEventFilter(self)
        record = _OverlayChip(chip, actions, name, timestamp_sec)
        self._chips.append(record)
        return record

    def add_widget(self, widget):
        self._layout.addWidget(widget)
        widget.setMouseTracking(True)
        widget.installEventFilter(self)

    def set_spacing_for_chips(self, spacing):
        """Spacing between the chips of a grid row (default 2 px)."""
        self._layout.setSpacing(spacing)

    def _notify_hover(self):
        if self._on_hover is not None:
            self._on_hover()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Enter, QEvent.Leave, QEvent.MouseMove):
            self._notify_hover()
        return False

    def enterEvent(self, event):
        self._notify_hover()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._notify_hover()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self._notify_hover()
        super().mouseMoveEvent(event)


class MainWindow(QMainWindow):
    selectionChanged = Signal(int)

    def __init__(self, folder, settings: Settings, initial_file=None):
        super().__init__()
        self.settings = settings
        self.folder = str(Path(folder).resolve())
        self.setWindowTitle(tr("main_window.title"))
        self.setStyleSheet(styles.BG)

        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)

        self.image_viewer = ImageViewer(self.settings, self)
        self.video_viewer = VideoViewer(self.settings, self)
        self.stack.addWidget(self.image_viewer)
        self.stack.addWidget(self.video_viewer)

        # "[x]" indicator shown in the top-right corner when the current
        # file is selected. Added as an unmanaged sibling of the stacked
        # pages so it stays on top regardless of which page is active.
        self.selection_indicator = QLabel("[x]", self.stack)
        self.selection_indicator.setStyleSheet(
            styles.SELECTION
        )
        self.selection_indicator.adjustSize()
        self.selection_indicator.hide()

        # Small "filename (x/total)" label, top-left corner. Always shown
        # while a file is loaded.
        self.file_info_label = QLabel(self.stack)
        self.file_info_label.setStyleSheet(styles.INFO_LABEL
        )
        self.file_info_label.hide()

        # Small "mm:ss / mm:ss" timestamp label, top-right corner (below
        # the selection indicator). Only shown while viewing a video.
        self.time_label = QLabel(self.stack)
        self.time_label.setStyleSheet(styles.INFO_LABEL
        )
        self.time_label.hide()
        self.video_viewer.player.positionChanged.connect(self._update_time_label)
        self.video_viewer.player.durationChanged.connect(self._update_time_label)
        # "Skip" tags: jump over the region that starts at such a tag (see
        # _compute_skip_ranges). Connected here so it runs on every seek/playback
        # step, whatever moved the position.
        self.video_viewer.player.positionChanged.connect(self._enforce_skip_tags)
        # Whether the next video FILE should start playing: tag-based
        # navigation (the Manage-tags magnifier and the arrows in tag mode)
        # follows the playback state of the file shown before - a playing
        # video is followed by a playing one, a paused video by a paused
        # one. Kept in sync with the real player state, and reset to
        # "play" whenever an image is shown (there is no video state to
        # carry over then).
        self._video_play_intent = True
        self.video_viewer.player.playbackStateChanged.connect(self._on_playback_state_changed)
        # A/B cut marks set with [ / ] - reflect them in the time label.
        self.video_viewer.cut_marks_changed.connect(self._update_time_label)

        # Timestamp-tag links are placed under the video's duration.  They
        # live in their own transparent container so their number can vary
        # freely from one video to another.
        self.timestamp_tags_widget = QWidget(self.stack)
        self.timestamp_tags_widget.setStyleSheet(styles.TRANSPARENT)
        self.timestamp_tags_layout = QVBoxLayout(self.timestamp_tags_widget)
        self.timestamp_tags_layout.setContentsMargins(0, 0, 0, 0)
        self.timestamp_tags_layout.setSpacing(3)
        self.timestamp_tags_layout.setAlignment(Qt.AlignRight | Qt.AlignTop)
        self._timestamp_tag_buttons = []
        # Hover state of the tag overlay: a label waits HOVER_SHOW_DELAY_MS
        # before its action strip appears below it; exactly one strip is
        # active at a time. The strip is a child of the stack outside the row
        # layout, so showing it never moves the labels. The small poll covers
        # pointer transitions where no label event arrives.
        self._hover_rows = []
        self._active_hover_chip = None
        self._pending_hover_chip = None
        self._hover_action_bars = []
        self._updating_overlay_hover = False
        self._hover_show_timer = QTimer(self)
        self._hover_show_timer.setSingleShot(True)
        self._hover_show_timer.setInterval(HOVER_SHOW_DELAY_MS)
        self._hover_show_timer.timeout.connect(self._show_pending_overlay_hover)
        self._hover_poll_timer = QTimer(self)
        self._hover_poll_timer.setInterval(HOVER_POLL_MS)
        self._hover_poll_timer.timeout.connect(self._update_overlay_hover)
        # Full sorted list of this video's (name, ts) timestamp tags,
        # independent of the currently visible window (which follows the
        # playback position - see _refresh_timestamp_tags_window).
        self._all_timestamp_tags = []
        # The file's COMPLETE timestamp-tag list - unlike _all_timestamp_tags
        # it is never narrowed by the "timestamp tag filter", because the
        # skip-tag regions must follow the media, not the overlay.
        self._file_timestamp_tags = []
        # Cached regions to jump over (see _compute_skip_ranges and
        # _recompute_skip_ranges) plus the duration they were computed
        # for, so a region running to the end of the video is refreshed
        # once the duration is known.
        self._skip_ranges = []
        self._skip_ranges_duration_ms = None
        self._checking_skip = False
        # The (name, ts) tags currently shown as buttons, used to detect
        # whether the visible window changed and needs a rebuild.
        self._visible_keys = []
        # Optional "timestamp tag filter" set by the Browse panel's
        # "Jump to matching timestamp tags" option: a set of tag names whose
        # timestamp tags are the only ones shown over the video and used
        # by the next/previous-timestamp navigation (E/Q). None = no
        # filter (all timestamp tags are shown).
        self.timestamp_tag_filter = None
        # {file_path: seconds} from the last Browse panel Apply: the
        # video at that path opens at its first timestamp-tagged moment.
        self._browse_tag_timestamps = {}
        # Optional minimum tag score set by the Browse panel's
        # "Skip tags with score below" option (None = no score filter):
        # timestamp tags below it are dimmed over the video and skipped by
        # the next/previous navigation, and tag-browse instances below it
        # are skipped too.
        self.timestamp_tag_min_score = None
        # Score of every entry of the current file (whole-file entries have
        # a None timestamp), and of the tag-browse instances (refreshed while
        # displaying/navigating).
        self._timestamp_tag_scores = {}
        self._tag_mode_scores = {}
        # Whole-file tags of the current file - shown above the timestamp
        # chips in a small grid (see _add_whole_file_rows).
        self._whole_file_tags = []
        self._whole_file_keys = []
        self.timestamp_tags_widget.hide()

        # Set of currently selected file paths. Persists until the app is
        # closed OR the browsed folder changes (e.g. via the dialog's
        # "Open" action) - see open_folder().
        self.selected_paths = set()

        # When True, next/prev navigation (and the file-info label) only
        # consider selected files - toggled via the "filter" shortcut.
        self.filter_active = False

        # Local tags database (SQLite) for the Tags Library feature.
        self.tags_db = TagsDatabase()

        # "Tag browse" mode: when active, next/prev walk through every
        # instance (file, or file+timestamp) of a chosen tag instead of
        # the current folder's media_items - these instances can point at
        # files outside the currently open folder.
        self.tag_mode_active = False
        self.tag_mode_name = None
        self.tag_mode_instances = []
        self.tag_mode_index = 0
        # Optional custom order of tag_mode_instances: {path: rank} built
        # by the magnifier preview (files by descending tag score). None =
        # the standard (path, timestamp) order used by Alt+T.
        self._tag_mode_rank = None
        # State of the current magnifier preview (see goto_tag_instance):
        # its tag, filter options and exact occurrence list, used to decide
        # whether the next click continues the sequence. None = no preview.
        self._magnifier_tour = None

        self._rescan_media()
        self.current_index = 0
        if initial_file:
            self.current_index = self._find_index(initial_file)
        self._dialog_open = False
        self._active_dialog = None
        # The standalone "Manage All Tags" window (F9), or None when closed.
        self._manage_tags_window = None
        # The modal keyboard-shortcuts reference window (F1), or None.
        self._shortcuts_dialog = None
        # The non-modal Browse panel (B), or None until it is first opened.
        self._browse_panel = None
        # The non-modal Tag Explorer panel (E), or None until first opened.
        self._tag_explorer_panel = None
        # The non-modal File Info Panel (T), or None until first opened.
        self._file_info_panel = None

        app = QApplication.instance()
        app.installEventFilter(self)

        self.showFullScreen()

        if self.media_items:
            self._show_current()
        else:
            self._show_message(tr("main_window.no_media_in_folder"))

    def release_video_handle(self):
        # Zatrzymanie NIE wystarczy - trzeba zwolnić samo źródło,
        # inaczej QMediaPlayer/WMF nadal trzyma uchwyt pliku.
        self.video_viewer.player.stop()
        self.video_viewer.player.setSource(QUrl())

        # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def current_path(self):
        if self.tag_mode_active:
            if not self.tag_mode_instances:
                return None
            return self.tag_mode_instances[self.tag_mode_index][0]
        if not self.media_items:
            return None
        return self.media_items[self.current_index][0]

    def current_kind(self):
        if self.tag_mode_active:
            if not self.tag_mode_instances:
                return None
            path = self.tag_mode_instances[self.tag_mode_index][0]
            return kind_for_path(
                path,
                self.settings.get("image_extensions", default=[]),
                self.settings.get("video_extensions", default=[]),
            ) or "image"
        if not self.media_items:
            return None
        return self.media_items[self.current_index][1]

    def _rescan_media(self):
        self.media_items = scan_media(
            self.folder,
            self.settings.get("image_extensions", default=[]),
            self.settings.get("video_extensions", default=[]),
        )

    def open_folder(self, folder_path):
        """Switch browsing to a different folder in the app itself (used
        by the file operation dialog's "Open" action): loads the first
        media file found there, and next/prev navigation from then on
        stays within this new folder. The selection is reset, since
        selections from the previous folder shouldn't carry over."""
        self.folder = str(Path(folder_path).resolve())
        self._rescan_media()
        self.current_index = 0
        self.selected_paths = set()
        self._notify_selection_changed()
        self.filter_active = False
        self.tag_mode_active = False
        self._tag_mode_rank = None
        self._magnifier_tour = None
        # A fresh folder is a new browsing context - drop any timestamp
        # tag filter coming from an earlier Browse panel confirmation.
        self.timestamp_tag_filter = None
        self.timestamp_tag_min_score = None
        self._tag_mode_scores = {}
        self._browse_tag_timestamps = {}
        self.video_viewer.stop()
        if self.media_items:
            self._show_current()
        else:
            self._show_message(tr("main_window.no_media_in_folder"))

    def _allowed_tag_instances(self, tag_name):
        """The instances of `tag_name` that pass the Browse panel's
        "Skip tags with score below" threshold (all of them when it is off),
        with the score cache refreshed for tag-mode navigation."""
        scored = self.tags_db.instances_for_tag_scored(tag_name)
        self._tag_mode_scores = {
            (path, ts): score for path, ts, score in scored
        }
        if self.timestamp_tag_min_score is None:
            return [(path, ts) for path, ts, _score in scored]
        return [
            (path, ts) for path, ts, score in scored
            if score >= self.timestamp_tag_min_score
        ]

    def enter_tag_browse_mode(self, tag_name):
        """Switch to "tag browse" mode (Alt+T): next/prev now walk through
        every instance of `tag_name` - a whole-file tag shows the file, a
        timestamp tag shows the file seeked to that second - regardless of
        which folder those files actually live in."""
        instances = self._allowed_tag_instances(tag_name)
        if not instances:
            return
        self.tags_db.mark_tag_viewed(tag_name)
        self.tag_mode_active = True
        self.tag_mode_name = tag_name
        self.tag_mode_instances = instances
        self.tag_mode_index = 0
        # Alt+T uses the standard (path, timestamp) order.
        self._tag_mode_rank = None
        self._magnifier_tour = None
        self._show_current()

    def _tag_preview_instances(
        self, tag_name, skip_images=False, skip_videos=False,
        min_score=None, only_tag=False, only_timestamp=False,
    ):
        """Choose and order the occurrences used by the tag preview.

        Files are ranked by their highest score for the tag (descending),
        then by filename/path; within a file the database order is kept
        (whole-file entry first, then timestamps ascending).  Nonexistent
        files and entries scored below `min_score` are dropped;
        skip_images / skip_videos drop files of that kind by extension;
        only_tag keeps only whole-file entries and only_timestamp keeps only
        timestamp entries.  Returns ``(ordered_instances, file_order)``.
        """
        scored = self.tags_db.instances_for_tag_scored(tag_name)
        self._tag_mode_scores = {
            (path, ts): score for path, ts, score in scored
        }
        image_exts = self.settings.get("image_extensions", default=[])
        video_exts = self.settings.get("video_extensions", default=[])
        by_file = {}
        for path, ts, score in scored:
            if not Path(path).exists():
                continue
            if min_score is not None and int(score) < int(min_score):
                continue
            if only_tag and ts is not None:
                continue
            if only_timestamp and ts is None:
                continue
            if skip_images or skip_videos:
                kind = kind_for_path(path, image_exts, video_exts)
                if skip_images and kind == "image":
                    continue
                if skip_videos and kind == "video":
                    continue
            by_file.setdefault(path, []).append((ts, int(score)))
        if not by_file:
            return [], []
        file_order = sorted(
            by_file,
            key=lambda path: (
                -max(score for _ts, score in by_file[path]),
                _tag_file_sort_key(path),
            ),
        )
        ordered = [
            (path, ts)
            for path in file_order
            for ts, _score in by_file[path]
        ]
        return ordered, file_order

    def goto_tag_instance(
        self, tag_name, skip_images=False, skip_videos=False,
        min_score=_USE_BROWSE_TAG_FILTER,
        only_tag=False, only_timestamp=False,
    ):
        """Magnifier action of the Tag Explorer and Manage All Tags
        windows: show the next occurrence of `tag_name`.

        The preview always walks the tag's files in descending order of
        their score (the highest score of any occurrence of the tag in
        that file; filename/path breaks ties).  The first click starts at
        the top-scored file; repeated clicks, and the arrow keys once
        tag-browse mode is active, keep walking the same sequence and wrap
        at the end.  Within one file the occurrences keep the database
        order: the whole-file entry first, then timestamps ascending.

        ``skip_images`` / ``skip_videos`` drop files of that kind by
        extension.  ``min_score`` drops entries scored below the threshold;
        ``None`` explicitly disables that filter.  When the argument is
        omitted (the legacy Manage All Tags call), the Browse panel's
        current score threshold is used instead.  ``only_tag`` keeps only
        whole-file entries, while ``only_timestamp`` keeps only timestamp
        entries (the Tag Explorer panel makes these two mutually
        exclusive).  Nonexistent files are ignored.

        The panel stays open - the file is changed through the normal
        display path, and tag-browse mode receives the filtered,
        score-ordered instances, so the arrows continue the same sequence
        afterwards."""
        if min_score is _USE_BROWSE_TAG_FILTER:
            min_score = self.timestamp_tag_min_score
        ordered, file_order = self._tag_preview_instances(
            tag_name, skip_images=skip_images,
            skip_videos=skip_videos, min_score=min_score,
            only_tag=only_tag, only_timestamp=only_timestamp,
        )
        if not ordered:
            return
        options = (
            bool(skip_images), bool(skip_videos), min_score,
            bool(only_tag), bool(only_timestamp),
        )
        previous = self._magnifier_tour
        same_preview = (
            previous is not None
            and previous.get("tag") == tag_name
            and previous.get("options") == options
            and previous.get("instances") == ordered
            and self.tag_mode_active
            and self.tag_mode_name == tag_name
        )
        self.tag_mode_active = True
        self.tag_mode_name = tag_name
        self.tag_mode_instances = ordered
        self._tag_mode_rank = {
            path: index for index, path in enumerate(file_order)
        }
        # The exact instance list + filters identify a running preview:
        # unchanged options continue from the current occurrence; a new
        # tag or changed filter starts again at the top-scored file.
        self._magnifier_tour = {
            "tag": tag_name,
            "options": options,
            "instances": ordered,
        }
        self.tags_db.mark_tag_viewed(tag_name)
        if same_preview and self.current_path() in self._tag_mode_rank:
            self._tag_mode_step(1)
            return
        self.tag_mode_index = 0
        self._show_current()

    def on_tag_deleted(self, tag_name):
        """Called by the Tag Explorer / Manage All Tags window right after a
        tag was removed from the database: leave tag-browse mode when that
        tag was being browsed, drop it from the timestamp-tag filter and
        refresh the overlays - without disturbing the file currently
        displayed."""
        if self.timestamp_tag_filter:
            remaining = {
                selected
                for selected in self.timestamp_tag_filter
                if not _tag_path_is_under(selected, tag_name)
            }
            self.timestamp_tag_filter = remaining or None
        if (self.tag_mode_active and self.tag_mode_name
                and _tag_path_is_under(self.tag_mode_name, tag_name)):
            target = self.current_path()
            self.tag_mode_active = False
            self.tag_mode_name = None
            self.tag_mode_instances = []
            self.tag_mode_index = 0
            self._tag_mode_rank = None
            self._tag_mode_scores = {}
            self._magnifier_tour = None
            if target and os.path.exists(target):
                # Keep showing the same file, now as an ordinary folder
                # entry, so navigation and the info label stay correct.
                self.folder = str(Path(target).parent)
                self._rescan_media()
                self.current_index = self._find_index(target)
            self._show_current()
            return
        if self.current_kind() == "video":
            self._update_timestamp_tags()

    def on_tag_merged(self, source, target):
        """Called by the Tag Explorer after a rename/merge.

        If the currently browsed tag was the edited tag or a descendant of
        it, its name follows the merge (the suffix below the source is kept)
        and the tag-browse instance list is rebuilt.  The overlay and other
        tag views are refreshed without reloading the displayed file."""
        if (self.tag_mode_active and self.tag_mode_name
                and _tag_path_is_under(self.tag_mode_name, source)):
            current_instance = None
            if 0 <= self.tag_mode_index < len(self.tag_mode_instances):
                current_instance = self.tag_mode_instances[
                    self.tag_mode_index
                ]
            suffix = _tag_suffix_after(self.tag_mode_name, source) or []
            new_name = target + (
                "." + ".".join(suffix) if suffix else ""
            )
            self.tag_mode_name = self.tags_db.normalize_tag(new_name)
            self._tag_mode_rank = None
            self._magnifier_tour = None
            self.tag_mode_instances = self._allowed_tag_instances(
                self.tag_mode_name
            )
            if not self.tag_mode_instances:
                target_path = self.current_path()
                self.tag_mode_active = False
                self.tag_mode_name = None
                self.tag_mode_instances = []
                self.tag_mode_index = 0
                self._tag_mode_rank = None
                self._tag_mode_scores = {}
                self._magnifier_tour = None
                if target_path and os.path.exists(target_path):
                    self.folder = str(Path(target_path).parent)
                    self._rescan_media()
                    self.current_index = self._find_index(target_path)
                self._show_current()
                return
            if current_instance in self.tag_mode_instances:
                self.tag_mode_index = self.tag_mode_instances.index(
                    current_instance
                )
            else:
                self.tag_mode_index = min(
                    self.tag_mode_index,
                    len(self.tag_mode_instances) - 1,
                )
            path = self.current_path()
            if path:
                self.setWindowTitle(tr(
                    "main_window.title_with_tag",
                    filename=os.path.basename(path),
                    tag=self.tag_mode_name,
                ))
            self._update_file_info_label()
        self._update_timestamp_tags()
        self._refresh_manage_tags_window()

    def _find_index(self, file_path):
        """Return the index of `file_path` in media_items, or 0 if not found."""
        target = str(Path(file_path).resolve())
        for i, (path, _kind) in enumerate(self.media_items):
            if str(Path(path).resolve()) == target:
                return i
        return 0

    def _show_message(self, text):
        self.image_viewer.clear()
        self.image_viewer.label.setText(text)
        self.image_viewer.label.setStyleSheet(styles.MESSAGE_TEXT)
        self.stack.setCurrentWidget(self.image_viewer)
        self.file_info_label.hide()
        self.time_label.hide()
        self._clear_timestamp_tags()
        self._update_selection_indicator()
        self._refresh_manage_tags_window()
        self._refresh_file_info_panel()

    def _show_current(self):
        if self.tag_mode_active:
            self._show_tag_instance()
            return
        if not self.media_items:
            self._show_message(tr("main_window.no_more_media"))
            return
        path, kind = self.media_items[self.current_index]
        self.video_viewer.stop()
        if kind == "image":
            # A photo carries no playback state, so the Play/Pause mode is
            # deliberately left untouched here - the next video still plays
            # (or stays paused) exactly as the previous one did.
            self.image_viewer.load(path)
            self.stack.setCurrentWidget(self.image_viewer)
            self.time_label.hide()
            # Photos have no timestamp chips, but their whole-file tags are
            # shown in the same overlay.
            self._update_timestamp_tags()
        else:
            start = self._browse_tag_timestamps.get(path)
            self.video_viewer.load(
                path,
                seek_ms=int(start) * 1000 if start is not None else None,
                autoplay=self._video_play_intent,
            )
            self.stack.setCurrentWidget(self.video_viewer)
            self.time_label.show()
            self._update_timestamp_tags()
            self._update_time_label()
        self.setWindowTitle(tr("main_window.title_with_file", filename=os.path.basename(path)))
        self._update_file_info_label()
        self._update_selection_indicator()
        self._refresh_manage_tags_window()

    def _show_tag_instance(self):
        if not self.tag_mode_instances:
            self._show_message(tr("main_window.no_files_with_tag"))
            return
        path, timestamp_sec = self.tag_mode_instances[self.tag_mode_index]

        if not Path(path).exists():
            # Stale database entry (the file was deleted, or moved outside
            # the app so retargeting never happened) - silently drop every
            # tag on it and move on to another instance, no warning.
            self.tags_db.remove_file(path)
            self.tag_mode_instances = [inst for inst in self.tag_mode_instances if inst[0] != path]
            if not self.tag_mode_instances:
                self._show_message(tr("main_window.no_files_with_tag"))
                return
            if self.tag_mode_index >= len(self.tag_mode_instances):
                self.tag_mode_index = 0
            self._show_tag_instance()
            return

        kind = self.current_kind()
        target_ms = int(timestamp_sec or 0) * 1000

        if kind == "video":
            # If this is the same file that's already loaded, just seek -
            # reloading would restart playback and cause a visible flicker
            # even though we're only jumping between timestamps.
            already_loaded = (
                self.stack.currentWidget() is self.video_viewer
                and self.video_viewer.player.source().toLocalFile() == path
            )
            if already_loaded:
                # A whole-file tag carries no time, so the current frame
                # stays as it is; a timestamp tag seeks to its second.
                if timestamp_sec is not None:
                    self.video_viewer.player.setPosition(target_ms)
            else:
                # Follow the playback state of the file shown before: a
                # playing video is followed by a playing one, a paused
                # video by a paused one (captured before stop(), which
                # itself reports the "stopped" state).
                autoplay = self._video_play_intent
                self.video_viewer.stop()
                self.video_viewer.load(path, seek_ms=target_ms, autoplay=autoplay)
                self.stack.setCurrentWidget(self.video_viewer)
            self.time_label.show()
            self._update_timestamp_tags()
            self._update_time_label()
        else:
            self.video_viewer.stop()
            # A photo carries no playback state, so the Play/Pause mode is
            # left untouched - the next video still plays (or stays paused)
            # exactly as the previous one did.
            self.image_viewer.load(path)
            self.stack.setCurrentWidget(self.image_viewer)
            self.time_label.hide()
            self._update_timestamp_tags()

        self.setWindowTitle(tr(
            "main_window.title_with_tag",
            filename=os.path.basename(path),
            tag=self.tag_mode_name,
        ))
        self._update_file_info_label()
        self._update_selection_indicator()
        self._refresh_manage_tags_window()

    def _update_file_info_label(self):
        """Set the top-left 'filename (x/total)' label. In filter mode,
        shows '(x/y -selected)'; in tag-browse mode, shows
        '(x/y -tag:NAME)' - x/y are the position among the relevant
        subset (selected files, or this tag's instances) instead of the
        full folder listing."""
        path = self.current_path()
        if not path:
            return
        filename = os.path.basename(path)

        if self.tag_mode_active:
            x = self.tag_mode_index + 1
            y = len(self.tag_mode_instances)
            text = tr(
                "main_window.file_info_tag",
                filename=filename, x=x, y=y, tag=self.tag_mode_name,
            )
        elif self.filter_active:
            selected_list = [p for p, _k in self.media_items if p in self.selected_paths]
            if path in selected_list:
                x = selected_list.index(path) + 1
                y = len(selected_list)
                text = tr("main_window.file_info_selected", filename=filename, x=x, y=y)
            else:
                # Edge case: filter is on but the current file somehow
                # isn't selected (e.g. it was just deselected). Fall back
                # to the normal counter until the next filtered navigation.
                text = tr(
                    "main_window.file_info",
                    filename=filename,
                    x=self.current_index + 1,
                    y=len(self.media_items),
                )
        else:
            text = tr(
                "main_window.file_info",
                filename=filename,
                x=self.current_index + 1,
                y=len(self.media_items),
            )

        self.file_info_label.setText(text)
        self.file_info_label.adjustSize()
        self.file_info_label.show()

    def _update_time_label(self, *_args):
        if self.current_kind() != "video":
            return
        player = self.video_viewer.player
        text = f"{_format_ms(player.position())} / {_format_ms(player.duration())}"
        cut_a, cut_b = self.video_viewer.get_cut_marks()
        if cut_a is not None or cut_b is not None:
            parts = []
            if cut_a is not None:
                parts.append(f"A {format_time(cut_a)}")
            if cut_b is not None:
                parts.append(f"B {format_time(cut_b)}")
            text += "  [" + " · ".join(parts) + "]"
        self.time_label.setText(text)
        self.time_label.adjustSize()
        self._refresh_timestamp_tags_window()
        self._position_overlays()

    def _clear_timestamp_tags(self):
        """Remove the whole tag overlay (whole-file rows, chips and "+"
        markers) and forget the current file's tag lists. Used when there is
        nothing to show or when displaying a full-screen message."""
        self._timestamp_tag_buttons = []
        self._visible_keys = []
        self._all_timestamp_tags = []
        self._file_timestamp_tags = []
        self._timestamp_tag_scores = {}
        self._whole_file_tags = []
        self._whole_file_keys = []
        self._skip_ranges = []
        self._skip_ranges_duration_ms = None
        self._remove_timestamp_tag_items()

    def _remove_timestamp_tag_items(self):
        """Delete every widget in the tag overlay layout (whole-file rows,
        chips and markers) without touching the cached tag lists (so the
        overlay can be rebuilt)."""
        self._timestamp_tag_buttons = []
        self._hover_show_timer.stop()
        self._hover_poll_timer.stop()
        self._active_hover_chip = None
        self._pending_hover_chip = None
        self._hover_rows = []
        # Action strips are children of the stack (not of the row), so they
        # must be removed together with the overlay they belonged to.
        for actions in self._hover_action_bars:
            actions.hide()
            actions.deleteLater()
        self._hover_action_bars = []
        self._visible_keys = []
        self._whole_file_keys = []
        while self.timestamp_tags_layout.count():
            item = self.timestamp_tags_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.timestamp_tags_widget.hide()

    def _update_timestamp_tags(self):
        """Reload the current file's tags (whole-file AND timestamp ones) and
        rebuild the tag overlay.

        Whole-file tags are shown for photos and videos alike - above the
        timestamp chips; they do not count towards the timestamp window
        limit."""
        self._refresh_file_info_panel()
        path = self.current_path()
        if not path:
            self._clear_timestamp_tags()
            return

        scored = self.tags_db.file_tags_scored(path)
        # Score of every entry of this file, used for the "+"/"-" buttons and
        # for the Browse panel's score filter. Whole-file entries are keyed
        # with a None timestamp.
        self._timestamp_tag_scores = {(name, ts): score for name, ts, score in scored}
        self._whole_file_tags = sorted(
            ((name, score) for name, ts, score in scored if ts is None),
            key=lambda item: item[0].lower(),
        )

        if self.current_kind() != "video":
            # A photo has no playback timeline: only the whole-file tags.
            self._all_timestamp_tags = []
            self._file_timestamp_tags = []
            self._skip_ranges = []
            self._skip_ranges_duration_ms = None
            self._refresh_timestamp_tags_window(force=True)
            return

        timestamped = [
            (name, int(ts), score)
            for name, ts, score in scored
            if ts is not None
        ]
        all_timestamp_tags = sorted(
            ((name, ts) for name, ts, _score in timestamped),
            key=lambda tag: tag[1],
        )
        # The skip-tag regions always follow the whole file, even while the
        # display filter below hides some tags.
        self._file_timestamp_tags = all_timestamp_tags
        # With the Browse panel's "Jump to matching timestamp tags" option
        # active, only timestamp tags of the chosen tags are shown.
        timestamp_tags = all_timestamp_tags
        if self.timestamp_tag_filter:
            timestamp_tags = [
                t for t in all_timestamp_tags if self._tag_filter_matches(t[0])
            ]
        self._all_timestamp_tags = list(timestamp_tags)
        self._recompute_skip_ranges()
        self._refresh_timestamp_tags_window(force=True)
        self._position_overlays()

    def _tag_filter_matches(self, name):
        """Whether a tag name passes the Browse panel's timestamp-tag name
        filter: a selected tag also covers its branching sub-tags."""
        if not self.timestamp_tag_filter:
            return True
        return any(
            _tag_path_is_under(name, selected)
            for selected in self.timestamp_tag_filter
        )

    # -- tag scores -------------------------------------------------------
    def _tag_score(self, name, timestamp_sec):
        """Score of one entry of the current file (0 if unknown).

        ``timestamp_sec`` is None for a whole-file tag."""
        key = (name, int(timestamp_sec) if timestamp_sec is not None else None)
        return self._timestamp_tag_scores.get(key, 0)

    def _tag_score_allowed(self, name, timestamp_sec):
        """Whether an entry passes the Browse panel's "Skip tags with score
        below" threshold (always True when no threshold is set)."""
        if self.timestamp_tag_min_score is None:
            return True
        return self._tag_score(name, timestamp_sec) >= self.timestamp_tag_min_score

    def _change_tag_score(self, name, timestamp_sec, delta):
        """One "+"/"-" press on a tag of the current file.

        ``timestamp_sec`` is None for a whole-file tag; either way the entry
        and the whole overlay are reloaded afterwards. The same tag's action
        strip is restored immediately so the user can click +/- repeatedly
        without the strip disappearing and without waiting for the hover
        delay again.
        """
        path = self.current_path()
        if not path:
            return
        self.tags_db.change_score(name, path, timestamp_sec, delta)
        self._update_timestamp_tags()
        self._update_time_label()
        record = self._find_overlay_chip(name, timestamp_sec)
        if record is not None:
            self._hover_show_timer.stop()
            self._pending_hover_chip = None
            self._set_active_hover_chip(record)
            if not self._hover_poll_timer.isActive():
                self._hover_poll_timer.start()

    def _find_overlay_chip(self, name, timestamp_sec):
        """Find the current overlay record for a (tag, timestamp) entry."""
        name_key = str(name).casefold()
        ts = int(timestamp_sec) if timestamp_sec is not None else None
        for row in self._hover_rows:
            for record in row._chips:
                if (record.timestamp_sec == ts
                        and record.name.casefold() == name_key):
                    return record
        return None

    @_pause_video_while_open
    def _edit_overlay_tag(self, name, timestamp_sec):
        """Open the shared Edit Tag form for a chip of the current file."""
        path = self.current_path()
        if not path:
            return
        score = self._tag_score(name, timestamp_sec)
        was_dialog_open = self._dialog_open
        # The editor is modal: block the global shortcuts while the user
        # types a tag name/time (F1 help keeps its own early path).
        self._dialog_open = True
        try:
            changed = edit_tag_entry(
                self, self.tags_db, path, name, timestamp_sec, score,
                on_show_timestamp=self.video_viewer.go_to_timestamp,
            )
        finally:
            self._dialog_open = was_dialog_open
        if changed:
            self._update_timestamp_tags()
            self._update_time_label()
            self._refresh_tag_explorer_panel()
        QTimer.singleShot(0, self._update_overlay_hover)

    # -- "skip" tags ------------------------------------------------------
    def _skip_tag_names(self):
        """Names of the timestamp tags that mark a region to jump over -
        the "skip_tags" setting (a list; a plain string is accepted too,
        for convenience). The camelCase spelling "skipTags" is accepted as
        an alias. Anything else (including a missing key) means "no skip
        tags" - the feature is simply off."""
        names = self.settings.get("skip_tags", default=None)
        if names is None:
            names = self.settings.get("skipTags", default=[])
        if isinstance(names, str):
            names = [names]
        if not isinstance(names, (list, tuple, set)):
            return set()
        return {str(name).strip() for name in names if str(name).strip()}

    def _recompute_skip_ranges(self):
        """Refresh the cached regions to jump over for the current video
        (see _compute_skip_ranges). The current duration is remembered so the
        regions are refreshed automatically once it becomes known."""
        duration_ms = self.video_viewer.player.duration()
        self._skip_ranges_duration_ms = duration_ms
        self._skip_ranges = _compute_skip_ranges(
            self._file_timestamp_tags, self._skip_tag_names(), duration_ms
        )

    def _enforce_skip_tags(self, position_ms):
        """Jump over a skip-tag region as soon as the playback position
        reaches its start. Regions running to the end of the video are
        refreshed lazily, because the duration can become known only after
        the file's tags were loaded."""
        if self._checking_skip:
            return
        if self.video_viewer.player.duration() != self._skip_ranges_duration_ms:
            self._recompute_skip_ranges()
        for start_ms, end_ms in self._skip_ranges:
            if start_ms <= position_ms < end_ms:
                self._checking_skip = True
                try:
                    self.video_viewer.player.setPosition(int(end_ms))
                finally:
                    self._checking_skip = False
                return

    def _on_playback_state_changed(self, state):
        """Keep _video_play_intent in sync with the real playback state, so
        tag-based navigation and the file browser start the next video the
        same way the current one is playing (or paused).

        Only real play/pause transitions count: the "stopped" state that
        switching to a photo (or reloading a file) produces must NOT reset
        the mode - showing a photo leaves the Play/Pause state untouched,
        so the next video still plays when it was playing before."""
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._video_play_intent = True
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self._video_play_intent = False

    def _refresh_timestamp_tags_window(self, force=False):
        """Recompute which timestamp tags fit on screen around the current
        playback position and rebuild the overlay when that window changes.

        The overlay also carries the current file's whole-file tags (shown
        above the chips), so it is built whenever either part changes.
        Called on every playback position change (via _update_time_label)
        and after the tag set itself changes (_update_timestamp_tags).
        Rebuilding the buttons is skipped while nothing changed - only the
        active-interval highlight is updated then.
        """
        whole = self._whole_file_tags
        if self._all_timestamp_tags and self.current_kind() == "video":
            limit = self.settings.get(
                "max_visible_timestamp_tags", default=MAX_VISIBLE_TIMESTAMP_TAGS
            )
            try:
                limit = max(1, int(limit))
            except (TypeError, ValueError):
                limit = MAX_VISIBLE_TIMESTAMP_TAGS
            current_second = max(self.video_viewer.player.position(), 0) // 1000
            visible, hidden_before, hidden_after = _visible_timestamp_tags(
                self._all_timestamp_tags, current_second, limit
            )
        else:
            visible, hidden_before, hidden_after = [], False, False

        if not whole and not visible:
            self._remove_timestamp_tag_items()
            return

        if (not force and visible == self._visible_keys
                and whole == self._whole_file_keys):
            self._update_active_timestamp_tag(self.video_viewer.player.position())
            return

        self._rebuild_tag_buttons(whole, visible, hidden_before, hidden_after)
        self._update_active_timestamp_tag(self.video_viewer.player.position())

    def _rebuild_tag_buttons(self, whole, visible, hidden_before, hidden_after):
        """(Re)create the overlay: the whole-file tag rows on top, then the
        timestamp-tag chips for ``visible`` with the "+" overflow markers."""
        self._remove_timestamp_tag_items()
        self._visible_keys = list(visible)
        self._whole_file_keys = list(whole)

        self._add_whole_file_rows(whole)

        self._add_more_marker(hidden_before)

        for name, ts in visible:
            row = self._hover_row()
            button = self._make_score_chip(row, name, self._tag_score(name, ts), ts)
            self.timestamp_tags_layout.addWidget(row, 0, Qt.AlignRight)
            self._timestamp_tag_buttons.append(
                (int(ts), button, not self._tag_score_allowed(name, ts))
            )

        self._add_more_marker(hidden_after)

        self.timestamp_tags_widget.adjustSize()
        self.timestamp_tags_widget.show()
        # The overlay's width changed (e.g. after a score click rewrote the
        # chips): keep its right edge anchored to the top-right corner before
        # evaluating hover, otherwise stationary rows shift left.
        self._position_overlays()
        # The pointer may already be over a tag: re-evaluate now that the new
        # rows have their geometry.
        QTimer.singleShot(0, self._update_overlay_hover)

    def _add_more_marker(self, visible):
        """Add the "..." row that means "more timestamp tags are hidden on
        that side".

        Unlike a right-aligned chip it does not touch the right edge: it is
        shifted inwards by roughly five characters, so it reads as an
        indicator rather than as part of the last chip."""
        marker = QLabel("...", self.timestamp_tags_widget)
        marker.setStyleSheet(styles.TS_MORE)
        marker.setAlignment(Qt.AlignCenter)
        row = QWidget(self.timestamp_tags_widget)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(marker)
        layout.addSpacing(self._more_marker_indent())
        row.setVisible(visible)
        self.timestamp_tags_layout.addWidget(row, 0, Qt.AlignRight)
        return row

    def _more_marker_indent(self):
        """Distance of the "..." marker from the right edge - about five
        characters of the overlay font."""
        metrics = QFontMetrics(self.timestamp_tags_widget.font())
        return max(metrics.horizontalAdvance("0") * 5, 5)

    def _add_whole_file_rows(self, whole):
        """Add the whole-file tags above the timestamp chips.

        They are laid out in a grid of at most ``whole_file_tags_per_row``
        chips in each of at most ``whole_file_tags_rows`` rows (settings,
        both default 4); any remaining tags are summarised by a "+N"
        marker. These chips are not part of the timestamp window, so they
        never count towards ``max_visible_timestamp_tags``."""
        per_row = self._positive_setting("whole_file_tags_per_row", 4)
        max_rows = self._positive_setting("whole_file_tags_rows", 4)
        shown = whole[:per_row * max_rows]
        hidden = len(whole) - len(shown)

        row = None
        for index, (name, score) in enumerate(shown):
            if index % per_row == 0:
                row = self._hover_row()
                row.set_spacing_for_chips(4)
                self.timestamp_tags_layout.addWidget(row, 0, Qt.AlignRight)
            self._make_score_chip(row, name, score, None)

        if hidden and row is not None:
            more = QLabel(f"+{hidden}", self.timestamp_tags_widget)
            more.setStyleSheet(styles.TS_MORE)
            more.setAlignment(Qt.AlignCenter)
            row.add_widget(more)

    def _make_score_chip(self, row, name, score, timestamp_sec):
        """Add one tag chip to `row` and return its label button.

        The three action buttons live in a floating _HoverTagActions strip
        (a child of the main stack), not in the row layout. MainWindow shows
        the strip only for the active tag and positions it over that label.
        ``timestamp_sec`` is None for a whole-file tag: clicking its name
        does nothing (there is no moment to seek to), while a timestamp chip
        seeks to its second on press.
        """
        if timestamp_sec is None:
            text = tr(
                "main_window.whole_file_tag_button_scored" if score
                else "main_window.whole_file_tag_button",
                name=name,
                score=score,
            )
        else:
            text = tr(
                "main_window.timestamp_tag_button_scored" if score
                else "main_window.timestamp_tag_button",
                name=name,
                time=_format_ms(int(timestamp_sec) * 1000),
                score=score,
            )

        actions = _HoverTagActions(self.stack)
        down = QPushButton("\u2212", actions)      # −
        down.setStyleSheet(styles.SCORE_BUTTON_LARGE)
        down.setFixedSize(26, 26)
        down.setCursor(Qt.PointingHandCursor)
        down.setToolTip(tr("main_window.tag_score_down_tooltip"))
        down.clicked.connect(
            lambda _checked=False, n=name, t=timestamp_sec: self._change_tag_score(n, t, -1)
        )
        actions.add_button(down)

        button = QPushButton(text, row)
        self._set_timestamp_tag_button_active(
            button, False, dim=not self._tag_score_allowed(name, timestamp_sec)
        )
        if timestamp_sec is not None:
            button.setCursor(Qt.PointingHandCursor)
            # Seek on press rather than release: this makes the action
            # immediate and avoids any later global mouse binding affecting
            # a completed click.
            button.pressed.connect(
                lambda timestamp=timestamp_sec: self.video_viewer.go_to_timestamp(timestamp)
            )

        up = QPushButton("+", actions)
        up.setStyleSheet(styles.SCORE_BUTTON_LARGE)
        up.setFixedSize(26, 26)
        up.setCursor(Qt.PointingHandCursor)
        up.setToolTip(tr("main_window.tag_score_up_tooltip"))
        up.clicked.connect(
            lambda _checked=False, n=name, t=timestamp_sec: self._change_tag_score(n, t, +1)
        )
        actions.add_button(up)

        edit = QPushButton(actions)
        edit.setIcon(icons.pencil_icon())
        edit.setIconSize(QSize(16, 16))
        edit.setFixedSize(26, 26)
        edit.setFlat(True)
        edit.setCursor(Qt.PointingHandCursor)
        edit.setToolTip(tr("tag_manage.edit_tooltip"))
        edit.setStyleSheet(styles.ICON_BUTTON)
        edit.clicked.connect(
            lambda _checked=False, n=name, t=timestamp_sec: self._edit_overlay_tag(n, t)
        )
        actions.add_button(edit)
        actions.finish()
        self._hover_action_bars.append(actions)
        row.add_chip(button, actions, name, timestamp_sec)
        return button

    def _hover_row(self):
        """A right-aligned row of tag labels; MainWindow handles hovering."""
        row = _HoverScoreRow(
            on_hover=self._update_overlay_hover,
            parent=self.timestamp_tags_widget,
        )
        self._hover_rows.append(row)
        return row

    @staticmethod
    def _widget_global_rect(widget):
        return widget.rect().translated(
            widget.mapToGlobal(widget.rect().topLeft())
        )

    @staticmethod
    def _point_in_rect(rect, position):
        """Inclusive point-in-rectangle test."""
        return (rect.left() <= position.x() <= rect.right()
                and rect.top() <= position.y() <= rect.bottom())

    def _overlay_label_target(self, position):
        """The tag label currently under the pointer, or None."""
        for row in self._hover_rows:
            if not row.isVisible():
                continue
            for record in row._chips:
                chip = record.button
                if not chip.isVisible():
                    continue
                if self._point_in_rect(
                        self._widget_global_rect(chip), position):
                    return record
        return None

    def _active_hover_rect(self, record):
        """Bounding rectangle of the whole label and all its buttons."""
        rect = self._widget_global_rect(record.button)
        if record.actions.isVisible():
            rect = rect.united(self._widget_global_rect(record.actions))
        return rect

    def _position_chip_actions(self, record):
        """Place a tag's action strip directly below its label.

        The strip is outside the row layout, so this moves only the buttons;
        the label (and every other tag) stays in place. The strip is aligned
        to the label's right edge, so for a short label it extends left.
        """
        actions = record.actions
        chip = record.button
        top_left = chip.mapTo(self.stack, chip.rect().topLeft())
        x = top_left.x() + chip.width() - actions.width()
        y = top_left.y() + chip.height() + HOVER_ACTION_GAP_PX
        actions.move(x, y)
        actions.raise_()

    @staticmethod
    def _set_tag_hover_highlight(record, enabled):
        """Keep a label highlighted while its action strip is open."""
        button = record.button
        value = "true" if enabled else "false"
        if button.property("tag_hover_active") == value:
            return
        button.setProperty("tag_hover_active", value)
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _set_active_hover_chip(self, record):
        """Exactly one tag may have its action strip visible at a time."""
        if record is self._active_hover_chip:
            if record is not None:
                self._set_tag_hover_highlight(record, True)
                self._position_chip_actions(record)
            return
        old = self._active_hover_chip
        self._active_hover_chip = record
        if old is not None:
            old.actions.hide()
            self._set_tag_hover_highlight(old, False)
        if record is not None:
            self._set_tag_hover_highlight(record, True)
            self._position_chip_actions(record)
            record.actions.show()
            record.actions.raise_()

    def _clear_overlay_hover(self):
        self._hover_show_timer.stop()
        self._hover_poll_timer.stop()
        self._pending_hover_chip = None
        self._set_active_hover_chip(None)

    def _update_overlay_hover(self):
        """Recompute hover state: 250 ms dwell, then one visible strip.

        Once the strip is visible the tag stays active while the pointer is
        anywhere in the bounding rectangle of its label and buttons; leaving
        that rectangle hides it immediately. A different tag must then be
        hovered for HOVER_SHOW_DELAY_MS before its strip appears.
        """
        if self._updating_overlay_hover:
            return
        self._updating_overlay_hover = True
        try:
            if (self._dialog_open
                    or QApplication.activeModalWidget() is not None
                    or self.timestamp_tags_widget.isHidden()
                    or not self._hover_rows):
                self._clear_overlay_hover()
                return
            position = QCursor.pos()
            active = self._active_hover_chip
            if active is not None:
                if self._point_in_rect(
                        self._active_hover_rect(active), position):
                    self._hover_show_timer.stop()
                    self._pending_hover_chip = None
                    if not self._hover_poll_timer.isActive():
                        self._hover_poll_timer.start()
                    self._position_chip_actions(active)
                    return
                # Left the label+buttons rectangle: hide immediately.
                self._hover_show_timer.stop()
                self._pending_hover_chip = None
                self._set_active_hover_chip(None)

            target = self._overlay_label_target(position)
            if target is None:
                self._hover_show_timer.stop()
                self._pending_hover_chip = None
                if self._hover_poll_timer.isActive():
                    self._hover_poll_timer.stop()
                return
            if target is not self._pending_hover_chip:
                self._pending_hover_chip = target
                self._hover_show_timer.start()
            elif not self._hover_show_timer.isActive():
                self._hover_show_timer.start()
            if not self._hover_poll_timer.isActive():
                self._hover_poll_timer.start()
        finally:
            self._updating_overlay_hover = False

    def _show_pending_overlay_hover(self):
        """The 250 ms dwell elapsed: reveal the pending tag's strip."""
        if self._updating_overlay_hover:
            return
        self._updating_overlay_hover = True
        try:
            if (self._dialog_open
                    or QApplication.activeModalWidget() is not None
                    or self.timestamp_tags_widget.isHidden()
                    or not self._hover_rows):
                self._clear_overlay_hover()
                return
            record = self._pending_hover_chip
            self._pending_hover_chip = None
            if record is None or self._active_hover_chip is not None:
                return
            # The pointer may have left the label during the delay.
            if not self._point_in_rect(
                    self._widget_global_rect(record.button), QCursor.pos()):
                return
            self._set_active_hover_chip(record)
            if not self._hover_poll_timer.isActive():
                self._hover_poll_timer.start()
        finally:
            self._updating_overlay_hover = False

    def _positive_setting(self, key, default):
        """Read an integer setting that must be at least 1."""
        try:
            value = int(self.settings.get(key, default=default))
        except (TypeError, ValueError):
            return default
        return max(1, value)

    @staticmethod
    def _set_timestamp_tag_button_active(button, active, dim=False):
        """Apply the standard timestamp style, optionally emphasizing it.
        ``dim`` marks a chip whose score is below the Browse panel's
        threshold - it stays visible but is greyed out."""
        button.setProperty("timestamp_tag_active", active)
        button.setProperty("timestamp_tag_dim", dim)
        if dim:
            button.setStyleSheet(styles.TS_LINK_DIM)
        elif active:
            button.setStyleSheet(styles.ACTIVE_TS_LINK)
        else:
            button.setStyleSheet(styles.TS_LINK)

    def _update_active_timestamp_tag(self, position_ms):
        """Bold the timestamp interval containing the playback position
        among the currently visible tags. Chips dimmed by the score filter
        never get emphasized."""
        if not self._timestamp_tag_buttons:
            return
        current_second = max(int(position_ms), 0) / 1000
        active_timestamp = max(
            (
                timestamp for timestamp, _button, dim in self._timestamp_tag_buttons
                if timestamp <= current_second and not dim
            ),
            default=None,
        )
        for timestamp, button, dim in self._timestamp_tag_buttons:
            active = timestamp == active_timestamp and not dim
            if (button.property("timestamp_tag_active") != active
                    or button.property("timestamp_tag_dim") != dim):
                self._set_timestamp_tag_button_active(button, active, dim)

    def next_item(self):
        if self.tag_mode_active:
            self._tag_mode_step(1)
            return
        if not self.media_items:
            return
        if self.filter_active:
            self._jump_predicate(lambda item: item[0] in self.selected_paths, direction=1)
        else:
            self.current_index = (self.current_index + 1) % len(self.media_items)
            self._show_current()

    def prev_item(self):
        if self.tag_mode_active:
            self._tag_mode_step(-1)
            return
        if not self.media_items:
            return
        if self.filter_active:
            self._jump_predicate(lambda item: item[0] in self.selected_paths, direction=-1)
        else:
            self.current_index = (self.current_index - 1) % len(self.media_items)
            self._show_current()

    def _jump_to_timestamp_tag(self, direction):
        """Jump to the next/previous timestamp-tagged second in the
        CURRENT video, relative to the current playback frame. Considers
        every timestamp tag on the file regardless of tag name (or only
        the timestamp tags of the tags chosen via the Browse panel's
        "Jump to matching timestamp tags" option when that filter is
        active), and works the same way whether browsing a folder or by tag.

        A second whose tags are all below the Browse panel's "Skip tags with
        score below" threshold is skipped, so the navigation only visits the
        highly rated moments."""
        if self.current_kind() != "video":
            return
        path = self.current_path()
        if not path:
            return
        scored = [
            (name, int(ts), score)
            for name, ts, score in self.tags_db.file_tags_scored(path)
            if ts is not None
        ]
        if self.timestamp_tag_filter:
            scored = [t for t in scored if self._tag_filter_matches(t[0])]
        timestamps = sorted({
            ts for name, ts, score in scored
            if self.timestamp_tag_min_score is None
            or score >= self.timestamp_tag_min_score
        })
        if not timestamps:
            return
        current_frame = self.video_viewer.player.position() // 1000

        if direction > 0:
            for ts in timestamps:
                if ts > current_frame:
                    self.video_viewer.player.setPosition(int(ts) * 1000)
                    return
            self.video_viewer.player.setPosition(int(timestamps[0]) * 1000)  # wrap
        else:
            for ts in reversed(timestamps):
                if ts < current_frame:
                    self.video_viewer.player.setPosition(int(ts) * 1000)
                    return
            self.video_viewer.player.setPosition(int(timestamps[-1]) * 1000)  # wrap

    def _tag_instance_key(self, path, timestamp_sec):
        """Sort key of one tag instance, matching the order of
        tag_mode_instances.

        Alt+T keeps the standard (path, timestamp) order; the magnifier
        preview installs a score-ordered file order in _tag_mode_rank.
        ``timestamp_sec`` None (whole-file) sorts as 0."""
        position = 0 if timestamp_sec is None else timestamp_sec
        rank = self._tag_mode_rank.get(path) if self._tag_mode_rank else None
        if rank is None:
            return (0, path, position)
        return (1, rank, position)

    def _tag_mode_step(self, direction):
        """Move to the next/previous tag instance, based on the ACTUAL
        current file and playback position rather than a stored index -
        so if the video has kept playing (or been seeked manually) past
        a tagged timestamp, Next/Prev still figures out the correct
        instance to jump to instead of relying on a stale counter.

        Instances are compared with _tag_instance_key: file order first,
        then the effective position (0 for a whole-file tag, the second
        for a timestamp tag). "Next" is the first instance strictly after
        the current position, "previous" the last one strictly before it -
        wrapping around at either end.
        """
        if not self.tag_mode_instances:
            return

        current_file = self.current_path()
        if self.current_kind() == "video":
            current_frame = self.video_viewer.player.position() // 1000
        else:
            current_frame = 0
        current_key = self._tag_instance_key(current_file, current_frame)

        if direction > 0:
            for i, (path, ts) in enumerate(self.tag_mode_instances):
                if self._tag_instance_key(path, ts) > current_key:
                    self.tag_mode_index = i
                    self._show_current()
                    return
            self.tag_mode_index = 0  # wrap around to the first instance
        else:
            for i in range(len(self.tag_mode_instances) - 1, -1, -1):
                path, ts = self.tag_mode_instances[i]
                if self._tag_instance_key(path, ts) < current_key:
                    self.tag_mode_index = i
                    self._show_current()
                    return
            self.tag_mode_index = len(self.tag_mode_instances) - 1  # wrap to the last

        self._show_current()

    def _jump_predicate(self, predicate, direction):
        """Move current_index forward/backward (direction=+1/-1), wrapping
        around the list, until an item matching `predicate` is found."""
        if not self.media_items:
            return
        n = len(self.media_items)
        idx = self.current_index
        for _ in range(n):
            idx = (idx + direction) % n
            if predicate(self.media_items[idx]):
                self.current_index = idx
                self._show_current()
                return

    def _remove_paths_and_advance(self, moved_paths):
        """After a successful MOVE operation (of one or many files): drop
        the moved items from media_items/selected_paths, and show the
        appropriate next item (advancing only if the current file itself
        was among the moved ones)."""
        if not self.media_items or not moved_paths:
            return

        moved_resolved = {str(Path(p).resolve()) for p in moved_paths}
        self.selected_paths -= {p for p in self.selected_paths if str(Path(p).resolve()) in moved_resolved}
        self._notify_selection_changed()
        self._disable_filter_if_nothing_selected()

        current_path_before = self.current_path()
        current_was_moved = (
            current_path_before is not None
            and str(Path(current_path_before).resolve()) in moved_resolved
        )

        self.media_items = [
            item for item in self.media_items
            if str(Path(item[0]).resolve()) not in moved_resolved
        ]

        if not self.media_items:
            self._show_message(tr("main_window.no_more_media"))
            return

        if current_was_moved:
            if self.current_index >= len(self.media_items):
                self.current_index = 0
            self._show_current()
        else:
            # The current file is still there; just refresh its index
            # (positions may have shifted) and update the overlays -
            # the total count in "(x/total)" has changed either way.
            target = str(Path(current_path_before).resolve()) if current_path_before else None
            for i, (p, _k) in enumerate(self.media_items):
                if str(Path(p).resolve()) == target:
                    self.current_index = i
                    break
            else:
                if self.current_index >= len(self.media_items):
                    self.current_index = 0
            self._update_file_info_label()
            self._update_selection_indicator()

    # ------------------------------------------------------------------
    # Multi-file selection
    # ------------------------------------------------------------------
    def _toggle_selection(self):
        path = self.current_path()
        if not path:
            return
        if path in self.selected_paths:
            self.selected_paths.discard(path)
        else:
            self.selected_paths.add(path)
        self._notify_selection_changed()
        self._disable_filter_if_nothing_selected()
        self._update_selection_indicator()
        if self.filter_active:
            self._update_file_info_label()

    def _toggle_filter(self):
        """Toggle "show only selected files" mode (default key: F)."""
        if not self.filter_active:
            if not self.selected_paths:
                return  # nothing to filter to - ignore
            self.filter_active = True
            if self.current_path() not in self.selected_paths:
                self._jump_predicate(lambda item: item[0] in self.selected_paths, direction=1)
                return  # _show_current() already ran and refreshed the label
            self._update_file_info_label()
        else:
            self.filter_active = False
            self._update_file_info_label()

    def _disable_filter_if_nothing_selected(self):
        if self.filter_active and not self.selected_paths:
            self.filter_active = False

    def _update_selection_indicator(self):
        path = self.current_path()
        is_selected = bool(path) and path in self.selected_paths
        self.selection_indicator.setVisible(is_selected)
        self._position_overlays()

    def _notify_selection_changed(self):
        """Tell the non-modal panel how many files are selected."""
        self.selectionChanged.emit(len(self.selected_paths))

    def _position_overlays(self):
        margin = 20
        w = self.stack.width()

        # Top-left: "filename (x/total)".
        self.file_info_label.move(margin, margin)
        self.file_info_label.raise_()

        # Top-right: "[x]" selection indicator, then the time label
        # stacked directly beneath it.
        x_sel = w - self.selection_indicator.width() - margin
        self.selection_indicator.move(max(x_sel, 0), margin)
        self.selection_indicator.raise_()

        y_time = margin
        if self.selection_indicator.isVisible():
            y_time = margin + self.selection_indicator.height() + 6
        x_time = w - self.time_label.width() - margin
        self.time_label.move(max(x_time, 0), y_time)
        self.time_label.raise_()

        # Timestamp-tag links continue the same top-right stack directly
        # below the duration label.
        y_tags = y_time + self.time_label.height() + 6
        x_tags = w - self.timestamp_tags_widget.width() - margin
        self.timestamp_tags_widget.move(max(x_tags, 0), y_tags)
        self.timestamp_tags_widget.raise_()
        # The action strip lives above the overlay; keep it anchored while
        # the window/layout moves, and keep it on top of the overlay.
        active = getattr(self, "_active_hover_chip", None)
        if active is not None:
            self._position_chip_actions(active)

    # ------------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_overlays()
        panel = getattr(self, "_browse_panel", None)
        if panel is not None and panel.isVisible():
            self._position_browse_panel(panel)
        tag_panel = getattr(self, "_tag_explorer_panel", None)
        if tag_panel is not None and tag_panel.isVisible():
            self._position_tag_explorer_panel(tag_panel)
        info_panel = getattr(self, "_file_info_panel", None)
        if info_panel is not None and info_panel.isVisible():
            self._position_file_info_panel(info_panel)

    # ------------------------------------------------------------------
    # Global input handling (installed as an application-wide event filter
    # so keyboard and mouse bindings work regardless of which media-viewer
    # child widget receives the event).  Mouse/wheel bindings are limited to
    # events that physically target this window; keyboard bindings stay
    # global except while a side panel owns the focus.
    # ------------------------------------------------------------------
    def _event_global_position(self, event):
        """Global cursor position of a mouse or wheel event."""
        if hasattr(event, "globalPosition"):
            return event.globalPosition().toPoint()
        return event.globalPos()

    def _pointer_widget(self, event):
        """The widget physically under the cursor for a mouse/wheel event."""
        return QApplication.widgetAt(self._event_global_position(event))

    def _is_main_window_mouse_event(self, obj, event):
        """Whether a mouse/wheel event physically targets this window.

        On X11 the application-wide filter sees pointer events on the
        top-level QWindow before the target QWidget.  The event's ``obj`` is
        then a QWindow, so checking only QWidget ancestry would miss (for
        example) the non-modal Browse panel and let MouseLeft pause the
        video.  Widget-level events trust their receiver, which also keeps
        synthetic tests independent of the real cursor position; QWindow
        events use the widget physically under the cursor.
        """
        if isinstance(obj, QWidget):
            return obj.window() is self
        target = self._pointer_widget(event)
        if isinstance(target, QWidget):
            return target.window() is self
        window = self.windowHandle()
        return window is not None and obj is window

    def _is_side_panel_key_event(self, obj, event):
        """Whether a keyboard event belongs to a non-modal side panel.

        The Browse panel, the Tag Explorer panel and the File Info Panel
        are separate windows, but MainWindow's application-wide event filter
        still sees their events.  They must not trigger media keyboard
        actions (a panel can have the focus while a video is showing).
        Mouse/wheel events are scoped separately by
        _is_main_window_mouse_event().
        """
        if event.type() not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        focus = QApplication.focusWidget()
        for attribute in (
            "_browse_panel", "_tag_explorer_panel", "_file_info_panel",
        ):
            panel = getattr(self, attribute, None)
            if panel is None or not panel.isVisible():
                continue
            if isinstance(obj, QWidget) and (
                    obj is panel or panel.isAncestorOf(obj)):
                return True
            if focus is not None and (
                    focus is panel or panel.isAncestorOf(focus)):
                return True
        return False

    def eventFilter(self, obj, event):
        if self._is_side_panel_key_event(obj, event):
            # Keep the video's CTRL-zoom state from sticking when the key is
            # released while the panel owns the keyboard.
            if (event.type() == QEvent.KeyRelease
                    and isinstance(event, QKeyEvent)
                    and event.key() == Qt.Key_Control):
                self.video_viewer.set_ctrl_pressed(False)
            return False
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            # if self._handle_active_dialog_input(event, obj):
            #     return True
            if self._handle_key_press(event):
                return True
        elif event.type() == QEvent.MouseButtonPress and isinstance(event, QMouseEvent):
            # if self._handle_active_dialog_input(event, obj):
            #     return True
            # A click in a side panel, a dialog or a pop-up menu belongs
            # to that window, never to the media bindings of this one.
            if not self._is_main_window_mouse_event(obj, event):
                return super().eventFilter(obj, event)
            # Timestamp tags are buttons, so let them receive the click
            # before evaluating MouseLeft as the video's pause shortcut.
            if self._is_timestamp_tag_click(obj, event):
                return super().eventFilter(obj, event)
            # The seek bar is a direct manipulation control, so it keeps
            # priority over configurable mouse bindings.
            if not self._is_video_progress_bar_click(obj, event):
                if self._handle_key_press(event):
                    return True
        elif event.type() == QEvent.KeyRelease and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key_Control:
                self.video_viewer.set_ctrl_pressed(False)
        elif event.type() == QEvent.Wheel and isinstance(event, QWheelEvent):
            if not self._is_main_window_mouse_event(obj, event):
                return super().eventFilter(obj, event)
            if self._handle_key_press(event):
                return True
        return super().eventFilter(obj, event)

    def _handle_active_dialog_input(self, event, obj) -> bool:
        """Route configurable bindings to the modal dialog, if it has any."""
        if not self._dialog_open or self._active_dialog is None:
            return False

        dialog = self._active_dialog
        # QMessageBox instances (for example, the confirmation to create a
        # destination folder) are separate top-level windows.  Do not send
        # their Enter/Escape keys back to the dialog underneath, otherwise
        # confirming the message box can reopen the same question in a loop.
        if isinstance(obj, QWidget) and obj.window() is not dialog:
            return False

        if isinstance(dialog, FileOperationDialog):
            return dialog._handle_dialog_key(event, obj)
        if isinstance(dialog, TagAssignDialog):
            return dialog._handle_key(event, obj)
        return False

    def _is_hover_action_widget(self, widget):
        """Whether `widget` is one of the floating tag action strips."""
        if not isinstance(widget, QWidget):
            return False
        return any(
            widget is actions or actions.isAncestorOf(widget)
            for actions in self._hover_action_bars
        )

    def _is_timestamp_tag_click(self, obj, event=None) -> bool:
        """Whether an event is aimed at the tag overlay or its action strip.

        The application-wide filter does not always report the button as
        ``obj``: depending on the Qt backend it may be its parent or the
        stacked page below it.  Check the widget physically under the mouse
        too, so MouseLeft can never steal a timestamp-tag click.

        The action strips are parented to the main stack rather than the
        overlay (so they are not clipped and do not affect the row layout),
        which is why they are checked separately here.
        """
        overlay_hidden = self.timestamp_tags_widget.isHidden()
        if self._is_hover_action_widget(obj):
            return True
        if not overlay_hidden and isinstance(obj, QWidget) and (
            obj is self.timestamp_tags_widget
            or self.timestamp_tags_widget.isAncestorOf(obj)
        ):
            return True

        if event is None:
            return False
        target = self._pointer_widget(event)
        if self._is_hover_action_widget(target):
            return True
        return (
            not overlay_hidden
            and isinstance(target, QWidget)
            and (
                target is self.timestamp_tags_widget
                or self.timestamp_tags_widget.isAncestorOf(target)
            )
        )

    def _is_video_progress_bar_click(self, obj, event: QMouseEvent) -> bool:
        """Whether a click is aimed at the video's timeline seek bar."""
        if self.current_kind() != "video":
            return False

        # The application-wide event filter can receive the event from the
        # view, its viewport, or another child. Its local coordinates are
        # therefore not reliably viewport coordinates. Convert through the
        # global position before asking the graphics view which item is hit.
        global_position = self._event_global_position(event)
        viewport_position = self.video_viewer.viewport().mapFromGlobal(global_position)
        item = self.video_viewer.itemAt(viewport_position)
        while item is not None:
            if item is self.video_viewer.progress_bar:
                return True
            item = item.parentItem()
        return False

    def _handle_key_press(self, event) -> bool:
        # Track CTRL state for the video progress-bar zoom effect. Never
        # consume it so it also reaches whichever widget has focus.
        if isinstance(event, QKeyEvent) and event.key() == Qt.Key_Control:
            self.video_viewer.set_ctrl_pressed(True)
            return False

        nav_keys = self.settings.get("navigation_keys", default={})
        # The shortcut reference is the one global action: it also opens
        # while another dialog owns the keyboard, so the whole app can be
        # inspected from there.
        if matches_any(event, nav_keys.get("show_shortcuts", ["F1"])):
            self._toggle_shortcuts_window()
            return True

        # While the reference is open, the dialog handles its own keys
        # (Esc/Enter). This must come before the special Escape routing for
        # the standalone Manage All Tags window: Esc must close the help,
        # not the window underneath it.
        if (self._shortcuts_dialog is not None
                and self._shortcuts_dialog.isVisible()):
            return False

        # Any modal dialog owns the keyboard.  Panels may open their own
        # modal dialogs (e.g. the Tag Explorer's edit form) without setting
        # _dialog_open, so check Qt's actual modal state as well.
        if QApplication.activeModalWidget() is not None:
            return False

        if self._dialog_open:
            # The open dialog owns the input. The standalone Manage All Tags
            # window is non-modal and may not be the active window on every
            # platform, so its Escape is routed here explicitly: Escape
            # closes that window, never the application. A modal dialog above
            # it (for example the Edit Tag form opened from the overlay) must
            # get its own Escape first.
            if (self._manage_tags_window is not None
                    and isinstance(event, QKeyEvent)
                    and event.key() == Qt.Key_Escape
                    and QApplication.activeModalWidget() is None):
                self._manage_tags_window.reject()
                return True
            return False  # let the open dialog handle its own bindings

        kind = self.current_kind()
        video_keys = self.settings.get("video_keys", default={})
        quick_tags = self.settings.get("quick_tags", default={})
        quick_timestamps, _quick_timestamps_key = quick_timestamps_map(
            self.settings
        )

        if matches_any(event, nav_keys.get("quit", ["Escape"])):
            self.close()
            return True

        # Toggle selection of the current file.
        if matches_any(event, nav_keys.get("toggle_select", ["/"])):
            self._toggle_selection()
            return True

        # Move to the system trash (current file, the selection, or the
        # files outside the selection - see _open_trash_dialog).
        if matches_any(event, nav_keys.get("trash_file", ["Delete"])):
            self._open_trash_dialog()
            return True

        # Toggle "show only selected files" filter mode.
        if matches_any(event, nav_keys.get("toggle_filter", ["F"])):
            self._toggle_filter()
            return True

        # In tag-browse mode, Next/Prev always walk through tag instances,
        # taking priority over both video seeking and normal navigation -
        # this must be checked before the video-context keys below,
        # otherwise Right/Left would just seek 15s instead of jumping to
        # the next tag instance while looking at a video.
        if self.tag_mode_active:
            if matches_any(event, nav_keys.get("next", ["Right", "PgDown"])):
                self.next_item()
                return True
            if matches_any(event, nav_keys.get("prev", ["Left", "PgUp"])):
                self.prev_item()
                return True

        # Context-specific VIDEO keys take priority over the general
        # next/prev for whichever physical key they share (by default,
        # Right/Left) - but only while a video is actually showing. Any
        # key NOT claimed here (e.g. PgDown/PgUp) falls through to the
        # general navigation check below regardless of kind.
        if kind == "video":
            seconds_small = video_keys.get("seek_small_seconds", 5)
            seconds = video_keys.get("seek_seconds", 15)
            seconds_big = video_keys.get("seek_big_seconds", 60)
            if matches_any(event, video_keys.get("small_seek_forward", ["Right"])):
                self.video_viewer.seek_seconds(seconds_small)
                return True
            if matches_any(event, video_keys.get("small_seek_backward", ["Left"])):
                self.video_viewer.seek_seconds(-seconds_small)
                return True
            if matches_any(event, video_keys.get("seek_forward", ["Shift+Right"])):
                self.video_viewer.seek_seconds(seconds)
                return True
            if matches_any(event, video_keys.get("seek_backward", ["Shift+Left"])):
                self.video_viewer.seek_seconds(-seconds)
                return True
            if matches_any(event, video_keys.get("big_seek_forward", ["Ctrl+Right"])):
                self.video_viewer.seek_seconds(seconds_big)
                return True
            if matches_any(event, video_keys.get("big_seek_backward", ["Ctrl+Left"])):
                self.video_viewer.seek_seconds(-seconds_big)
                return True
            if matches_any(event, video_keys.get("toggle_pause", ["Space", "MouseLeft"])):
                self.video_viewer.toggle_pause()
                return True
            if matches_any(event, video_keys.get("next_timestamp_tag", ["E"])):
                self._jump_to_timestamp_tag(1)
                return True
            if matches_any(event, video_keys.get("prev_timestamp_tag", ["Q"])):
                self._jump_to_timestamp_tag(-1)
                return True
            # Cutting: set the A/B marks and open the cut dialog.
            if matches_any(event, video_keys.get("set_cut_start", ["["])):
                self._set_cut_mark("start")
                return True
            if matches_any(event, video_keys.get("set_cut_end", ["]"])):
                self._set_cut_mark("end")
                return True
            if matches_any(event, video_keys.get("show_cut_dialog", ["X"])):
                self._open_cut_dialog()
                return True

        # General next/prev - always moves to the next/previous file in
        # the folder, regardless of whether it's an image or a video.
        if matches_any(event, nav_keys.get("next", ["Right", "PgDown"])):
            self.next_item()
            return True
        if matches_any(event, nav_keys.get("prev", ["Left", "PgUp"])):
            self.prev_item()
            return True

        # File operation dialog triggers (available for both images and videos)
        if matches_any(event, nav_keys.get("show_copy_dialog", ["C"])):
            self._open_file_dialog(default_action="copy")
            return True
        if matches_any(event, nav_keys.get("show_move_dialog", ["M"])):
            self._open_file_dialog(default_action="move")
            return True
        if matches_any(event, nav_keys.get("show_browse_panel", ["B"])):
            self._toggle_browse_panel()
            return True
        if matches_any(
                event, nav_keys.get("show_tag_explorer_panel", ["E"])):
            self._toggle_tag_explorer_panel()
            return True

        # Tags Library
        if matches_any(event, nav_keys.get("show_tag_selected_dialog", ["Ctrl+T"])):
            self._open_tag_assign_dialog()
            return True
        if matches_any(event, nav_keys.get("show_manage_tags_dialog", ["T"])):
            self._toggle_file_info_panel()
            return True
        if matches_any(event, nav_keys.get("show_manage_all_tags_dialog", ["F9"])):
            self._toggle_manage_all_tags_window()
            return True
        if matches_any(event, nav_keys.get("show_browse_tag_dialog", ["Alt+T"])):
            self._open_tag_browse_dialog()
            return True

        # Database management
        if matches_any(event, nav_keys.get("show_db_management_dialog", ["F10"])):
            self._open_db_management_dialog()
            return True

        # Quick Timestamps (video only): assign at the current playback
        # second.  Checked before quick tags so on a video a quick-timestamp
        # binding wins over a quick-tag binding using the same key.
        if kind == "video":
            matching_quick_timestamp = matching_trigger(
                event, quick_timestamps.keys()
            )
            if matching_quick_timestamp:
                self._assign_quick_timestamp(
                    quick_timestamps.get(matching_quick_timestamp)
                )
                return True

        # Quick Tags
        matching_quick_tag = matching_trigger(event, quick_tags.keys())
        if matching_quick_tag:
            self.tags_db.assign_tag(quick_tags.get(matching_quick_tag),self.current_path())
            self._update_timestamp_tags()
            self._refresh_tag_explorer_panel()


        return False

    # ------------------------------------------------------------------
    # Video cutting
    # ------------------------------------------------------------------
    def _set_cut_mark(self, which):
        """Set the A ("start") or B ("end") cut mark at the current
        playback position (keys [ / ] while watching a video)."""
        if self.current_kind() != "video":
            return
        position = self.video_viewer.player.position()
        if position < 0:
            return
        if which == "start":
            self.video_viewer.set_cut_start(position)
        else:
            self.video_viewer.set_cut_end(position)
        self._update_time_label()

    @_pause_video_while_open
    def _open_cut_dialog(self):
        current = self.current_path()
        if not current or self.current_kind() != "video":
            return
        cut_a, cut_b = self.video_viewer.get_cut_marks()
        duration = self.video_viewer.player.duration()
        self._dialog_open = True
        dialog = CutDialog(
            source_path=current,
            folder=Path(current).parent,
            settings=self.settings,
            duration_ms=duration,
            a_ms=cut_a,
            b_ms=cut_b,
            parent=self,
        )
        self._active_dialog = dialog
        dialog.exec()
        self._dialog_open = False
        self._active_dialog = None

        if dialog.result_path:
            self._handle_cut_result(dialog, source_path=current)

    def _handle_cut_result(self, dialog, source_path):
        """Post-cut bookkeeping shared by the dialog flow and tests:
        copy the source's timestamp tags that fall inside the fragment,
        jump to the new file when it landed in the browsed folder and
        confirm the result."""
        out_path = dialog.result_path
        if not out_path:
            return

        # Copy timestamp tags from the source video that lie within the
        # produced fragment, shifted by its (possibly key-frame-snapped)
        # start - e.g. a tag at 0:12 of a fragment cut from 0:10.7 becomes
        # a tag at ~0:01 of the new file. Whole-file tags stay behind.
        if (dialog.result_start_ms is not None
                and dialog.result_end_ms is not None
                and Path(out_path).suffix.lower() in self.settings.get(
                    "video_extensions", default=[])):
            try:
                self.tags_db.copy_timestamp_tags_to_fragment(
                    source_path, out_path,
                    dialog.result_start_ms, dialog.result_end_ms,
                )
            except Exception:  # noqa: BLE001 - never block the cut on tag copies
                pass

        same_folder = Path(out_path).parent.resolve() == Path(self.folder).resolve()
        if same_folder:
            # The new file appeared in the currently browsed folder - rescan
            # and jump straight to it so it is immediately visible/playable.
            self._rescan_media()
            self.current_index = self._find_index(out_path)
            if self.media_items:
                self._show_current()
            else:
                self._show_message(tr("main_window.no_media_in_folder"))
            # The freshly loaded cut file auto-plays - pause it so no audio
            # runs behind the confirmation box (the _pause_video_while_open
            # wrapper resumes playback once the box closes).
            if self.current_kind() == "video" and not self.video_viewer.is_paused():
                self.video_viewer.pause()
        # Modal confirmation. The app-wide event filter must not interpret
        # clicks/keys aimed at the message box as global shortcuts (e.g.
        # MouseLeft = pause/resume while a video is showing), otherwise the
        # OK button would never receive the click. Keeping _dialog_open set
        # suppresses all global bindings for the box's lifetime.
        self._dialog_open = True
        try:
            QMessageBox.information(
                self,
                tr("cut.success_title"),
                tr("cut.saved_to", path=out_path),
            )
        finally:
            self._dialog_open = False


    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Move to trash (Delete) - current file, selection, or its complement
    # ------------------------------------------------------------------
    @_pause_video_while_open
    def _open_trash_dialog(self, current_only=False):
        """Delete key / File Info Panel: ask what should go to the system
        trash, then do it.

        Without a selection (or with ``current_only``) the question is
        simply about the current file; with a selection, the selection, the
        files outside it (inside the list being browsed) or just the current
        file can be trashed."""
        current = self.current_path()
        if not current:
            return
        if current_only:
            selected = []
            unselected = []
        else:
            selected = [p for p, _kind in self.media_items if p in self.selected_paths]
            unselected = [p for p, _kind in self.media_items if p not in self.selected_paths]

        self._dialog_open = True
        dialog = TrashConfirmDialog(
            current_file=current,
            selected_count=len(selected),
            unselected_count=len(unselected),
            parent=self,
        )
        self._active_dialog = dialog
        dialog.exec()
        self._dialog_open = False
        self._active_dialog = None

        choice = dialog.choice
        dialog.deleteLater()
        if choice is None:
            self._update_selection_indicator()
            return
        if current_only:
            paths = [current]
        elif choice == TRASH_SELECTED:
            paths = selected
        elif choice == TRASH_UNSELECTED:
            paths = unselected
        else:
            paths = [current]
        self._trash_files(paths)

    def _trash_files(self, paths):
        """Move `paths` to the system trash; drop them from the file list
        and report whichever ones could not be moved."""
        paths = [path for path in paths if path]
        if not paths:
            return
        trashed, failed = move_to_trash(paths)
        if trashed:
            self._remove_paths_and_advance(trashed)
        if failed:
            details = "\n".join(
                f"{Path(path).name}: {error}" for path, error in failed[:10]
            )
            if len(failed) > 10:
                details += "\n" + tr_plural("trash_dialog.more_failures", len(failed) - 10)
            QMessageBox.warning(
                self,
                tr("trash_dialog.failed_title"),
                tr_plural("trash_dialog.failed_message", len(failed), details=details),
            )

    @_pause_video_while_open
    def _open_file_dialog(self, default_action, current_only=False):
        current = self.current_path()
        if not current:
            return
        if current_only:
            media_items = [(current, self.current_kind())]
            selected_paths = set()
        else:
            media_items = self.media_items
            selected_paths = self.selected_paths
        self._dialog_open = True
        dialog = FileOperationDialog(
            current_file=current,
            settings=self.settings,
            default_action=default_action,
            media_items=media_items,
            selected_paths=selected_paths,
            tags_db=self.tags_db,
            parent=self,
        )
        if current_only:
            dialog.context_current_radio.setChecked(True)
        self._active_dialog = dialog
        dialog.exec()
        self._dialog_open = False
        self._active_dialog = None

        if dialog.performed_action == "move" and dialog.affected_paths:
            self._remove_paths_and_advance(dialog.affected_paths)
        else:
            # Even on copy/cancel, the selection may have changed via the
            # dialog's invert/select-all actions - refresh the indicator.
            self._disable_filter_if_nothing_selected()
            self._update_selection_indicator()
        self._notify_selection_changed()

    # ------------------------------------------------------------------
    # Browse panel (non-modal, B)
    # ------------------------------------------------------------------
    def _ensure_browse_panel(self):
        panel = self._browse_panel
        if panel is None:
            panel = BrowsePanel(
                self.settings, self.folder, self.tags_db, parent=self
            )
            panel.applyRequested.connect(self._on_browse_panel_apply)
            panel.hideRequested.connect(self._hide_browse_panel)
            panel.tagExplorerRequested.connect(
                self._show_tag_explorer_panel
            )
            self.selectionChanged.connect(panel.set_selection_count)
            panel.set_selection_count(len(self.selected_paths))
            self._browse_panel = panel
        return panel

    def _position_browse_panel(self, panel):
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        panel.setGeometry(
            available.x(), available.y(),
            BROWSE_PANEL_WIDTH, max(1, available.height()),
        )

    def _show_browse_panel(self):
        tag_panel = self._tag_explorer_panel
        if tag_panel is not None and tag_panel.isVisible():
            tag_panel.hide()
        panel = self._ensure_browse_panel()
        panel.set_selection_count(len(self.selected_paths))
        self._position_browse_panel(panel)
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.focus_active_section()

    def _hide_browse_panel(self):
        panel = self._browse_panel
        if panel is not None:
            panel.hide()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)

    def _toggle_browse_panel(self):
        panel = self._browse_panel
        if panel is not None and panel.isVisible():
            self._hide_browse_panel()
        else:
            self._show_browse_panel()

    def _browse_panel_message(self, key, warning=False):
        """Show a panel-owned message and return focus to the panel."""
        parent = self._browse_panel or self
        title = tr("main_window.title")
        message = tr(key)
        # The message box is modal; keep the main shortcuts out of it just
        # like the other dialogs do.
        was_dialog_open = self._dialog_open
        self._dialog_open = True
        try:
            if warning:
                QMessageBox.warning(parent, title, message)
            else:
                QMessageBox.information(parent, title, message)
        finally:
            self._dialog_open = was_dialog_open
        if self._browse_panel is not None:
            self._browse_panel.raise_()
            self._browse_panel.activateWindow()
            self._browse_panel.focus_active_section()

    def _on_browse_panel_apply(self, state):
        if self._apply_browse_panel_state(state):
            self._hide_browse_panel()

    def _apply_browse_panel_state(self, state):
        folder_mode = state.folder_mode
        if folder_mode == "browse":
            path_text = (state.folder_path or "").strip()
            if not path_text:
                self._browse_panel_message(
                    "browse_panel.missing_folder", warning=True
                )
                return False
            candidate = Path(path_text).expanduser()
            if not candidate.is_dir():
                self._browse_panel_message(
                    "browse_panel.folder_not_found", warning=True
                )
                return False
            folder_path = str(candidate.resolve())
        elif folder_mode == "current":
            folder_path = self.folder
            if not Path(folder_path).is_dir():
                self._browse_panel_message(
                    "browse_panel.folder_not_found", warning=True
                )
                return False
        elif folder_mode == "any":
            folder_path = None
        else:
            return False

        score_threshold = (
            int(state.min_score)
            if state.score_filter and state.tags else None
        )
        items = media_items_for_mode(
            folder_mode, folder_path, bool(state.include_subfolders),
            self.tags_db, self.settings,
        )
        items = filter_media_items_by_tags(
            items, state.tags, state.tag_match, self.tags_db,
            min_score=score_threshold,
        )
        if state.skip_images:
            items = [item for item in items if item[1] != "image"]
        if state.skip_videos:
            items = [item for item in items if item[1] != "video"]
        if state.skip_not_selected:
            items = [
                item for item in items if item[0] in self.selected_paths
            ]
        sort_scores = (
            tag_scores_for_files(items, state.tags, self.tags_db)
            if state.sort_by == "score" and state.tags else None
        )
        items = sort_media_items(items, state.sort_by, scores=sort_scores)
        jump_enabled = bool(
            state.jump_to_matching_timestamps and state.tags
        )
        tag_starts = (
            tag_timestamp_starts(
                items, state.tags, self.tags_db,
                min_score=score_threshold,
            )
            if jump_enabled else {}
        )
        if not items:
            self._browse_panel_message("main_window.no_matching_media")
            return False

        previous_current = self.current_path()
        new_paths = {path for path, _kind in items}
        self.selected_paths = {
            path for path in self.selected_paths if path in new_paths
        }
        self._notify_selection_changed()

        if folder_mode in ("current", "browse"):
            self.folder = folder_path
        self.media_items = items
        current_stayed = previous_current in new_paths
        if current_stayed:
            self.current_index = next(
                (i for i, (path, _kind) in enumerate(items)
                 if path == previous_current),
                0,
            )
        else:
            self.current_index = 0

        # A new browse result replaces the old tag-browse / filter context.
        self.filter_active = False
        self.tag_mode_active = False
        self.tag_mode_name = None
        self.tag_mode_instances = []
        self.tag_mode_index = 0
        self._tag_mode_rank = None
        self._magnifier_tour = None
        self._tag_mode_scores = {}
        self.timestamp_tag_filter = set(state.tags) if jump_enabled else None
        self.timestamp_tag_min_score = score_threshold
        self._browse_tag_timestamps = tag_starts

        if current_stayed:
            # Stay on the displayed file without reloading the media (so a
            # playing video keeps its position); only the list/counter state
            # changes.  With Jump on, a video immediately seeks to its first
            # matching timestamp.
            if (jump_enabled
                    and self.stack.currentWidget() is self.video_viewer
                    and previous_current in tag_starts):
                self.video_viewer.go_to_timestamp(
                    tag_starts[previous_current]
                )
                self._update_time_label()
            self._update_file_info_label()
            self._update_timestamp_tags()
            self._update_selection_indicator()
            self._refresh_manage_tags_window()
        else:
            self.video_viewer.stop()
            self._show_current()

        panel = self._browse_panel
        if panel is not None and folder_mode == "browse":
            panel.set_current_folder(self.folder)
        return True

    # ------------------------------------------------------------------
    # Tag Explorer panel (non-modal, E)
    # ------------------------------------------------------------------
    def _ensure_tag_explorer_panel(self):
        panel = self._tag_explorer_panel
        if panel is None:
            panel = TagExplorerPanel(
                self.settings, self.tags_db, parent=self
            )
            panel.hideRequested.connect(self._hide_tag_explorer_panel)
            panel.browseRequested.connect(self._show_browse_panel)
            panel.showTagRequested.connect(self._preview_tag_from_explorer)
            panel.tagDeleted.connect(self.on_tag_deleted)
            panel.tagMerged.connect(self.on_tag_merged)
            self._tag_explorer_panel = panel
        return panel

    def _position_tag_explorer_panel(self, panel):
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        panel.setGeometry(
            available.x(), available.y(),
            TAG_EXPLORER_PANEL_WIDTH, max(1, available.height()),
        )

    def _show_tag_explorer_panel(self):
        browse = self._browse_panel
        if browse is not None and browse.isVisible():
            browse.hide()
        panel = self._ensure_tag_explorer_panel()
        self._position_tag_explorer_panel(panel)
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.focus_list()

    def _hide_tag_explorer_panel(self):
        panel = self._tag_explorer_panel
        if panel is not None:
            panel.hide()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)

    def _toggle_tag_explorer_panel(self):
        panel = self._tag_explorer_panel
        if panel is not None and panel.isVisible():
            self._hide_tag_explorer_panel()
        else:
            self._show_tag_explorer_panel()

    def _refresh_tag_explorer_panel(self):
        panel = getattr(self, "_tag_explorer_panel", None)
        if panel is not None and panel.isVisible():
            panel.reload()

    def _preview_tag_from_explorer(self, tag_name, options):
        """Run the Tag Explorer's magnifier with its current bottom
        filters (the panel passes them as one options dict)."""
        options = options or {}
        self.goto_tag_instance(
            tag_name,
            skip_images=bool(options.get("skip_images")),
            skip_videos=bool(options.get("skip_videos")),
            min_score=options.get("min_score"),
            only_tag=bool(options.get("only_tag")),
            only_timestamp=bool(options.get("only_timestamp")),
        )

    # ------------------------------------------------------------------
    # File Info Panel (non-modal, T)
    # ------------------------------------------------------------------
    def _ensure_file_info_panel(self):
        panel = self._file_info_panel
        if panel is None:
            panel = FileInfoPanel(self.settings, self.tags_db, parent=self)
            panel.hideRequested.connect(self._hide_file_info_panel)
            panel.moveRequested.connect(
                lambda: self._open_file_dialog("move", current_only=True)
            )
            panel.copyRequested.connect(
                lambda: self._open_file_dialog("copy", current_only=True)
            )
            panel.deleteRequested.connect(
                lambda: self._open_trash_dialog(current_only=True)
            )
            panel.addTagRequested.connect(self._on_file_info_add_tag)
            panel.removeTagRequested.connect(self._on_file_info_remove_tag)
            panel.changeScoreRequested.connect(
                self._on_file_info_change_score
            )
            panel.editTagRequested.connect(self._edit_overlay_tag)
            panel.seekRequested.connect(self.video_viewer.go_to_timestamp)
            self.video_viewer.player.positionChanged.connect(
                panel.set_playback_ms
            )
            self._file_info_panel = panel
        return panel

    def _position_file_info_panel(self, panel):
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        panel.setGeometry(
            available.x() + available.width() - FILE_INFO_PANEL_WIDTH,
            available.y(),
            FILE_INFO_PANEL_WIDTH,
            max(1, available.height()),
        )

    def _show_file_info_panel(self):
        current = self.current_path()
        if not current:
            return
        panel = self._ensure_file_info_panel()
        panel.set_current_file(current, self.current_kind())
        self._position_file_info_panel(panel)
        panel.show()
        # set_current_file resets the playback second when the file changed;
        # refresh the highlight once the panel is visible again.
        panel.set_playback_ms(self.video_viewer.player.position())
        panel.raise_()
        panel.activateWindow()
        panel.focus_primary()

    def _hide_file_info_panel(self):
        panel = self._file_info_panel
        if panel is not None:
            panel.hide()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)

    def _toggle_file_info_panel(self):
        panel = self._file_info_panel
        if panel is not None and panel.isVisible():
            self._hide_file_info_panel()
        else:
            self._show_file_info_panel()

    def _refresh_file_info_panel(self, force=False):
        panel = getattr(self, "_file_info_panel", None)
        if panel is None:
            return
        if not force and not panel.isVisible():
            return
        panel.set_current_file(self.current_path(), self.current_kind())
        panel.set_playback_ms(self.video_viewer.player.position())

    def _on_file_info_add_tag(self, name, as_timestamp):
        path = self.current_path()
        if not path:
            return
        normalized = self.tags_db.normalize_tag(name)
        if not normalized:
            return
        if as_timestamp:
            if self.current_kind() != "video":
                return
            timestamp_sec = max(
                int(self.video_viewer.player.position()) // 1000, 0
            )
            self.tags_db.assign_tag(
                normalized, path, timestamp_sec=timestamp_sec
            )
        else:
            self.tags_db.assign_tag(normalized, path)
        self._update_timestamp_tags()
        self._refresh_tag_explorer_panel()

    def _on_file_info_remove_tag(self, name, timestamp_sec):
        path = self.current_path()
        if not path:
            return
        self.tags_db.remove_tag(name, path, timestamp_sec=timestamp_sec)
        self._update_timestamp_tags()
        self._refresh_tag_explorer_panel()

    def _on_file_info_change_score(self, name, timestamp_sec, delta):
        path = self.current_path()
        if not path:
            return
        if self.tags_db.change_score(
                name, path, timestamp_sec, delta
        ) is None:
            return
        self._update_timestamp_tags()

    def _assign_quick_timestamp(self, name):
        """Assign a quick-timestamp tag at the current video second."""
        path = self.current_path()
        if not path or self.current_kind() != "video":
            return
        normalized = self.tags_db.normalize_tag(name)
        if not normalized:
            return
        second = max(int(self.video_viewer.player.position()) // 1000, 0)
        self.tags_db.assign_tag(normalized, path, timestamp_sec=second)
        self._update_timestamp_tags()
        self._refresh_tag_explorer_panel()


    # ------------------------------------------------------------------
    # Tags Library
    # ------------------------------------------------------------------
    @_pause_video_while_open
    def _open_tag_assign_dialog(self):
        current = self.current_path()
        if not current:
            return
        self._dialog_open = True
        dialog = TagAssignDialog(
            current_file=current,
            settings=self.settings,
            tags_db=self.tags_db,
            media_items=self.media_items if not self.tag_mode_active else [(current, self.current_kind())],
            selected_paths=self.selected_paths,
            parent=self,
        )
        self._active_dialog = dialog
        dialog.exec()
        self._dialog_open = False
        self._active_dialog = None
        if dialog.assigned:
            self._update_timestamp_tags()
            self._refresh_tag_explorer_panel()
        self._disable_filter_if_nothing_selected()
        self._update_selection_indicator()
        self._notify_selection_changed()


    # -- standalone "Manage All Tags" window (F9) -------------------------
    def _refresh_manage_tags_window(self):
        """Let the open Manage All Tags window update its Play/Pause button
        after the displayed file changed."""
        window = self._manage_tags_window
        if window is not None:
            window.refresh_playback()

    def _toggle_manage_all_tags_window(self):
        """F9: open the standalone Manage All Tags window, or bring it to
        the front when it is already open."""
        window = self._manage_tags_window
        if window is not None and window.isVisible():
            window.raise_()
            window.activateWindow()
            return
        self._open_manage_all_tags_window()

    def _open_manage_all_tags_window(self):
        is_video = self.current_kind() == "video"
        was_playing = is_video and not self.video_viewer.is_paused()
        if was_playing:
            self.video_viewer.toggle_pause()
        tag_panel = self._tag_explorer_panel
        if tag_panel is not None and tag_panel.isVisible():
            tag_panel.hide()

        window = ManageTagsDialog(tags_db=self.tags_db, main_window=self, parent=self)
        window.setModal(False)
        window.finished.connect(
            lambda _result, playing=was_playing: self._on_manage_tags_window_closed(playing)
        )
        self._manage_tags_window = window
        # While this window is open the main window must not run its global
        # shortcuts: it is fullscreen and may keep the keyboard focus, so
        # otherwise typing in the window would quit the application (Escape),
        # select files ("/"), open dialogs ("M") or toggle playback (any
        # click). Direct manipulation on the video (progress bar, timestamp
        # chips) keeps working, exactly as with the other dialogs.
        self._dialog_open = True
        window.show()
        window.raise_()
        window.activateWindow()
        window.setFocus()

    def _on_manage_tags_window_closed(self, was_playing):
        """The standalone window was closed: leave playback as the user set
        it with the Play/Pause button, or restore the state from opening."""
        window = self._manage_tags_window
        touched = window.playback_touched if window is not None else False
        self._manage_tags_window = None
        self._dialog_open = False
        if was_playing and not touched and self.current_kind() == "video":
            self.video_viewer.toggle_pause()
        self._update_timestamp_tags()
        self._refresh_tag_explorer_panel()
        if window is not None:
            window.deleteLater()

    @_pause_video_while_open
    def _open_tag_browse_dialog(self):
        self._dialog_open = True
        dialog = TagBrowseDialog(settings=self.settings, tags_db=self.tags_db, parent=self)
        dialog.exec()
        self._dialog_open = False

        if dialog.confirmed and dialog.selected_tag:
            self.enter_tag_browse_mode(dialog.selected_tag)

    @_pause_video_while_open
    def _open_db_management_dialog(self):
        """Open the database maintenance window (F10) - compacting, CSV
        import/export. Tag maintenance lives in its own windows now
        (Tag Explorer with E, "Manage All Tags" with F9, the File Info
        Panel with T)."""
        self._dialog_open = True
        dialog = DbManagementDialog(tags_db=self.tags_db, parent=self)
        self._active_dialog = dialog
        dialog.exec()
        self._dialog_open = False
        self._active_dialog = None
        self._refresh_tag_explorer_panel()

    # ------------------------------------------------------------------
    # Keyboard-shortcuts reference (F1)
    # ------------------------------------------------------------------
    def _toggle_shortcuts_window(self):
        """F1: show the shortcut reference, or raise it if already open."""
        dialog = self._shortcuts_dialog
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return
        self._open_shortcuts_window()

    @_pause_video_while_open
    def _open_shortcuts_window(self):
        """Open the reference of all effective shortcuts and settings path."""
        dialog = self._shortcuts_dialog
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return
        # F1 works from dialogs too: put the reference above the active
        # modal dialog (or the active window, e.g. Manage All Tags), not
        # behind it.
        parent = QApplication.activeModalWidget()
        if not isinstance(parent, QWidget):
            parent = QApplication.activeWindow()
        if not isinstance(parent, QWidget):
            parent = self

        dialog = ShortcutsDialog(self.settings, parent=parent)
        self._shortcuts_dialog = dialog
        was_dialog_open = self._dialog_open
        self._dialog_open = True
        try:
            dialog.exec()
        finally:
            self._dialog_open = was_dialog_open
            self._shortcuts_dialog = None
            dialog.deleteLater()

    def closeEvent(self, event):
        app = QApplication.instance()
        app.removeEventFilter(self)
        super().closeEvent(event)
