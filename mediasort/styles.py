"""Central stylesheet definitions for MediaSort.

Every UI style lives in this module so widgets only ever reference named
constants (e.g. ``styles.DIALOG``, ``styles.INFO_LABEL``) instead of
inline stylesheet strings. Constants are named without a ``_STYLE`` suffix;
usage pattern:

    from . import styles
    widget.setStyleSheet(styles.INFO_LABEL)

Palette: a dark-blue theme. All backgrounds share one base color
(COLOR_BG) with no variations; panels, lists and inputs are separated by a
brighter matching border (COLOR_BORDER). Colors and font sizes are defined
once as variables and reused by every style instead of being hardcoded per
style. RGB-component variables (``*_RGB``) exist for painting code
(QColor, scene brushes, progress bar).
"""

# ---------------------------------------------------------------------------
# Palette: colors
# ---------------------------------------------------------------------------
# Base dark-blue background - used for every background, no variations.
COLOR_BG = "#010b13"
# Slightly lighter surface for small numeric inputs (the Browse panel's
# tag score field), so the field is actually visible on the dialog
# background instead of blending into it.
COLOR_INPUT_BG = "#0b1e2d"
# Translucent variant of COLOR_BG for overlays drawn on top of media
# (file info, time label, timestamp chips, selection indicator).
COLOR_BG_TRANSLUCENT = "rgba(4, 28, 50, 200)"
# RGB components of COLOR_BG, for painting code.
COLOR_BG_RGB = (1, 11, 19)

# Brighter matching blue used for panel/list/input borders.
COLOR_BORDER = "#1868ad"
# RGB components of COLOR_BORDER, for painting code.
COLOR_BORDER_RGB = (24, 104, 173)
# Slightly lighter blue for focused/hovered borders.
COLOR_BORDER_ACTIVE = "#2f8fd8"
# Translucent accent for hover states drawn on top of media.
COLOR_ACCENT_TRANSLUCENT = "rgba(24, 104, 173, 180)"

# Main text color.
COLOR_TEXT = "#fefefe"
# RGB components of COLOR_TEXT, for painting code.
COLOR_TEXT_RGB = (254, 254, 254)
# Muted text (hints, secondary/info labels).
COLOR_TEXT_MUTED = "#9db4c8"
# Darker text for disabled/inactive fields - still readable on the dark
# background, but clearly distinguishable from active widgets.
COLOR_TEXT_DISABLED = "#4a5d72"
# Dimmer border for disabled input fields (line edits, lists, checkbox
# indicators), so inactive fields don't look like active ones.
COLOR_BORDER_DISABLED = "#0d3a63"
# Hover tint for links and flat buttons.
COLOR_HOVER = "#8ec8ff"
# Destructive action color (delete links).
COLOR_DANGER = "#ff8080"
# Selected-file indicator accent.
COLOR_SELECTION = "#33ff66"

# Video progress bar (functional accents, kept as-is for readability).
COLOR_PROGRESS_TRACK = (10, 44, 80)    # unfilled track, slightly lighter than bg
COLOR_PROGRESS_FILL = (220, 30, 30)    # played portion, red

# Cut-range markers drawn on the video progress bar: start (A) is green,
# end (B) is orange, the selected range gets a translucent highlight.
COLOR_CUT_RANGE_RGB = (24, 104, 173)
COLOR_CUT_START_RGB = (51, 255, 102)
COLOR_CUT_END_RGB = (255, 170, 40)

# ---------------------------------------------------------------------------
# Palette: font sizes (px)
# ---------------------------------------------------------------------------
FONT_SIZE_HINT = 11        # small gray hint lines at the bottom of dialogs
FONT_SIZE_SMALL = 12       # overlay labels, timestamp chips
FONT_SIZE_MESSAGE = 18     # full-screen messages (no media, load errors)
FONT_SIZE_INDICATOR = 20   # "[x]" selection indicator
FONT_SIZE_COUNT = 22       # big count in the selection preview row

# ---------------------------------------------------------------------------
# Base theme for every dialog
# ---------------------------------------------------------------------------
DIALOG = " ".join([
    f"QDialog {{ background-color: {COLOR_BG}; color: {COLOR_TEXT}; }}",
    f"QLabel, QCheckBox, QRadioButton {{ color: {COLOR_TEXT}; }}",
    f"QGroupBox {{ color: {COLOR_TEXT}; font-weight: bold; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 4px; margin-top: 8px; }}",
    "QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }",
    # Checkbox indicators must be clearly visible on the dark background:
    # a bordered box that fills with the accent color when checked.
    f"QCheckBox::indicator {{ width: 14px; height: 14px; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 2px; "
    f"background-color: {COLOR_BG}; }}",
    f"QCheckBox::indicator:hover {{ border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QCheckBox::indicator:checked {{ background-color: {COLOR_BORDER}; "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QCheckBox::indicator:checked:hover {{ background-color: {COLOR_BORDER_ACTIVE}; }}",
    # Disabled/inactive fields: clearly dimmed text (and borders for
    # inputs and group boxes), so they don't look almost identical to
    # active ones.
    f"QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled, "
    f"QGroupBox:disabled, QPushButton:disabled {{ color: {COLOR_TEXT_DISABLED}; }}",
    f"QGroupBox:disabled {{ border-color: {COLOR_BORDER_DISABLED}; }}",
    f"QLineEdit:disabled, QListWidget:disabled, QSpinBox:disabled "
    f"{{ color: {COLOR_TEXT_DISABLED}; "
    f"border-color: {COLOR_BORDER_DISABLED}; }}",
    f"QCheckBox::indicator:disabled {{ border-color: {COLOR_BORDER_DISABLED}; }}",
    # A list inside a group box (e.g. the Browse panel's folder list)
    # inherits the frame from the group box - drop its own border so it
    # doesn't render a double frame; focus restores a bright border.
    "QGroupBox QListWidget { border: none; background: transparent; }",
    f"QGroupBox QListWidget:focus {{ border: 1px solid {COLOR_BORDER_ACTIVE}; }}",
    f"QLineEdit {{ background-color: {COLOR_BG}; color: {COLOR_TEXT}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 3px; padding: 2px 4px; "
    f"selection-background-color: {COLOR_BORDER}; selection-color: {COLOR_TEXT}; }}",
    # Numeric input (the Browse panel's tag score field): a slightly
    # lighter surface than the dialog, so the field is clearly visible.
    f"QSpinBox {{ background-color: {COLOR_INPUT_BG}; color: {COLOR_TEXT}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 3px; padding: 1px 2px; "
    f"selection-background-color: {COLOR_BORDER}; selection-color: {COLOR_TEXT}; }}",
    f"QSpinBox:focus {{ border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QSpinBox:disabled {{ color: {COLOR_TEXT_DISABLED}; "
    f"background-color: {COLOR_BG}; border-color: {COLOR_BORDER_DISABLED}; }}",
    f"QListWidget {{ background-color: {COLOR_BG}; color: {COLOR_TEXT}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 3px; }}",
    f"QLineEdit:focus, QListWidget:focus, QSpinBox:focus {{ border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QListWidget::item:selected {{ background-color: {COLOR_BORDER}; }}",
    f"QPushButton {{ color: {COLOR_TEXT}; text-decoration: underline; "
    "border: none; background: transparent; padding: 0; }",
    f"QPushButton:hover {{ color: {COLOR_HOVER}; }}",
])


def _link_style(color, hover):
    """Flat underlined link-style button with a single hover tint."""
    return " ".join([
        f"QPushButton {{ color: {color}; text-decoration: underline; "
        "border: none; background: transparent; padding: 0; }",
        f"QPushButton:hover {{ color: {hover}; }}",
    ])


# Neutral (non-destructive) link-style button, e.g. "Pokaż".
LINK = _link_style(COLOR_TEXT, COLOR_HOVER)

# Destructive link-style button, e.g. "Usuń".
DEL_LINK = _link_style(COLOR_DANGER, COLOR_HOVER)

# Compact "×" remove icon for list rows (destructive, but without the
# underline that DEL_LINK gives to text links).
REMOVE_ICON = " ".join([
    f"QPushButton {{ color: {COLOR_DANGER}; border: none; background: transparent; "
    "padding: 0 6px; font-size: 15px; font-weight: bold; }",
    f"QPushButton:hover {{ color: {COLOR_HOVER}; }}",
])

# Compact, borderless icon-only button used in list rows (the magnifier and
# trash of the "Manage tags" window). The icon itself carries the colour,
# the stylesheet only provides the hover highlight.
ICON_BUTTON = " ".join([
    "QPushButton { background: transparent; border: none; padding: 2px; }",
    f"QPushButton:hover {{ background-color: {COLOR_BORDER}; border-radius: 3px; }}",
    "QPushButton:disabled { background: transparent; }",
])

# ---------------------------------------------------------------------------
# Real (non-link) push buttons for primary/secondary dialog actions.
# A widget-level stylesheet overrides the flat link look that styles.DIALOG
# gives to every QPushButton, so these read as actual buttons.
# ---------------------------------------------------------------------------

# Primary action (e.g. "Wytnij"): filled accent button.
PRIMARY_BUTTON = " ".join([
    f"QPushButton {{ background-color: {COLOR_BORDER}; color: {COLOR_TEXT}; "
    "border: 1px solid #2f8fd8; border-radius: 4px; padding: 6px 20px; "
    "font-weight: bold; min-height: 18px; }",
    f"QPushButton:hover {{ background-color: {COLOR_BORDER_ACTIVE}; }}",
    "QPushButton:pressed { background-color: #0f4a7d; }",
    f"QPushButton:focus {{ border: 1px solid {COLOR_HOVER}; }}",
    f"QPushButton:disabled {{ background-color: {COLOR_BG}; color: "
    f"{COLOR_TEXT_DISABLED}; border-color: {COLOR_BORDER_DISABLED}; }}",
])

# Secondary action (e.g. "Anuluj"): outline button.
SECONDARY_BUTTON = " ".join([
    f"QPushButton {{ background-color: {COLOR_BG}; color: {COLOR_TEXT}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 4px; "
    "padding: 6px 20px; min-height: 18px; }",
    f"QPushButton:hover {{ border-color: {COLOR_BORDER_ACTIVE}; "
    "background-color: rgba(24, 104, 173, 70); }",
    f"QPushButton:focus {{ border: 1px solid {COLOR_HOVER}; }}",
    f"QPushButton:disabled {{ color: {COLOR_TEXT_DISABLED}; "
    f"border-color: {COLOR_BORDER_DISABLED}; background-color: {COLOR_BG}; }}",
])

# Muted italic text used for small descriptive labels.
INFO = f"color: {COLOR_TEXT_MUTED}; font-style: italic;"

# Small muted hint text shown at the bottom of dialogs.
HINT = f"color: {COLOR_TEXT_MUTED}; font-size: {FONT_SIZE_HINT}px;"

# Keyboard-shortcuts reference window (F1).
SHORTCUTS_HEADING = (
    f"color: {COLOR_TEXT}; font-size: 16px; font-weight: bold;"
)
SHORTCUTS_SECTION = (
    f"color: {COLOR_HOVER}; font-size: 14px; font-weight: bold; "
    "padding-top: 6px;"
)
SHORTCUTS_COLUMN_HEADER = (
    f"color: {COLOR_TEXT_MUTED}; font-size: {FONT_SIZE_SMALL}px; "
    "font-weight: bold;"
)
SHORTCUTS_KEYS = f"color: {COLOR_TEXT}; font-weight: bold;"
SHORTCUTS_SCROLL = " ".join([
    f"QScrollArea {{ background-color: {COLOR_BG}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 3px; }}",
    f"QWidget#shortcutsContent {{ background-color: {COLOR_BG}; }}",
])

# Overlay label in the top corners of the main window (file info, time).
INFO_LABEL = (
    f"color: {COLOR_TEXT}; background-color: {COLOR_BG_TRANSLUCENT}; "
    f"font-size: {FONT_SIZE_SMALL}px; padding: 2px 8px; border-radius: 3px;"
)

# Big bold count shown between the first/last thumbnails in the
# selection preview row.
SELECTION_PREVIEW = (
    f"color: {COLOR_TEXT}; font-size: {FONT_SIZE_COUNT}px; "
    "font-weight: bold; padding: 0 12px;"
)

# Thumbnail tile: same background as everything else, separated by the
# standard brighter border.
THUMB = f"background-color: {COLOR_BG}; border: 1px solid {COLOR_BORDER};"


def _ts_link_style(bold=False, color=None):
    """Timestamp-tag seek chip overlaid on the video; ``bold`` marks the
    interval containing the playback position.  Plain dark background, no
    border - the translucent chip alone stands out on video."""
    weight = "font-weight: bold; " if bold else ""
    text_color = color or COLOR_TEXT
    return " ".join([
        f"QPushButton {{ color: {text_color}; background-color: {COLOR_BG_TRANSLUCENT}; "
        f"font-size: {FONT_SIZE_SMALL}px; {weight}padding: 2px 8px; "
        f"border-radius: 3px; }}",
        f"QPushButton:hover {{ background-color: {COLOR_ACCENT_TRANSLUCENT}; }}",
        # Keeps the label highlighted while its action strip is open, even
        # when the pointer is over the buttons below it.
        f'QPushButton[tag_hover_active="true"] '
        f'{{ background-color: {COLOR_ACCENT_TRANSLUCENT}; }}',
    ])


# Timestamp-tag seek chip (inactive).
TS_LINK = _ts_link_style()
# Timestamp-tag seek chip (active interval).
ACTIVE_TS_LINK = _ts_link_style(bold=True)
# Timestamp-tag chip whose tag score is below the Browse panel's
# "Skip tags with score below" threshold - dimmed and skipped by next/previous.
TS_LINK_DIM = _ts_link_style(color=COLOR_TEXT_DISABLED)

# Small "+"/"-" score buttons next to a tag (video overlay and the
# File Info Panel). Look like a smaller timestamp chip.
SCORE_BUTTON = " ".join([
    f"QPushButton {{ color: {COLOR_TEXT}; background-color: {COLOR_BG_TRANSLUCENT}; "
    f"font-size: {FONT_SIZE_SMALL}px; font-weight: bold; padding: 0px 6px; "
    "border-radius: 3px; }",
    f"QPushButton:hover {{ background-color: {COLOR_ACCENT_TRANSLUCENT}; }}",
    f"QPushButton:disabled {{ color: {COLOR_TEXT_DISABLED}; }}",
])

# Action strip shown below the hovered tag: minus, plus and pencil. It is
# parented outside the tag row, so showing it never changes the row layout.
# The opaque background masks any content underneath; the strip has no outer
# margin/border so its right edge (and the right edge of the last button)
# aligns with the tag label's right edge.
TAG_ACTION_BAR = " ".join([
    f"QFrame#hoverTagActions {{ background-color: {COLOR_BG}; "
    "border-radius: 3px; }",
])

# The "-"/"+" score buttons over the media are only revealed while the
# pointer is over the active tag, so they can be considerably larger than
# the inline version above (which is used inside the tag windows). They
# have no background of their own: only the glyph shows over the action
# strip, with a subtle tint while the pointer is directly on the button.
SCORE_BUTTON_LARGE = " ".join([
    f"QPushButton {{ color: {COLOR_TEXT}; background: transparent; "
    f"font-size: {FONT_SIZE_MESSAGE}px; font-weight: bold; padding: 0px; }}",
    f"QPushButton:hover {{ background-color: {COLOR_ACCENT_TRANSLUCENT}; "
    "border-radius: 5px; }",
    f"QPushButton:disabled {{ color: {COLOR_TEXT_DISABLED}; }}",
])

# Small "+" marker shown above/below the timestamp-tag stack when tags
# exist that are hidden (don't fit in the visible window).
TS_MORE = (
    f"color: {COLOR_TEXT_MUTED}; background-color: {COLOR_BG_TRANSLUCENT}; "
    f"font-size: {FONT_SIZE_SMALL}px; font-weight: bold; "
    "padding: 0px 8px; border-radius: 3px;"
)

# Row label of a tag list in the tag windows. These are deliberately tiny
# stylesheets (not the whole DIALOG sheet): the active one is re-applied on
# every playback step, and a heavy sheet on a child widget forces Qt to
# re-polish the style tree each time.
FILE_TAG_ROW = f"color: {COLOR_TEXT};"

# Muted occurrence count shown next to a tag name.
TAG_COUNT = f"color: {COLOR_TEXT_MUTED};"

# Row label of the tag(s) currently shown at the playback position in the
# File Info Panel - mirrors the emphasized chip over the video.
FILE_TAG_ACTIVE = f"color: {COLOR_HOVER}; font-weight: bold;"

# "[x]" selected-file indicator shown in the top-right corner.
SELECTION = (
    f"color: {COLOR_SELECTION}; background-color: {COLOR_BG_TRANSLUCENT}; "
    f"font-size: {FONT_SIZE_INDICATOR}px; font-weight: bold; "
    "padding: 4px 10px; border-radius: 4px;"
)

# Plain base background used by the main window and the media viewers.
BG = f"background-color: {COLOR_BG};"

# Full-screen message text (e.g. "no media files in folder", image errors).
MESSAGE_TEXT = (
    f"color: {COLOR_TEXT}; background-color: {COLOR_BG}; "
    f"font-size: {FONT_SIZE_MESSAGE}px;"
)

# Bold label, e.g. the browse dialog's match count.
BOLD_LABEL = f"font-weight: bold; color: {COLOR_TEXT};"

# Progress bar inside dialogs (e.g. the cut dialog while FFmpeg runs).
PROGRESS = " ".join([
    f"QProgressBar {{ background-color: {COLOR_BG}; border: 1px solid "
    f"{COLOR_BORDER}; border-radius: 3px; text-align: center; "
    f"color: {COLOR_TEXT}; }}",
    f"QProgressBar::chunk {{ background-color: {COLOR_BORDER}; "
    "border-radius: 2px; }",
])

# Fully transparent background (timestamp-tag overlay container).
TRANSPARENT = "background: transparent;"

# ---------------------------------------------------------------------------
# Browse panel (non-modal panel at the left edge of the main window)
# ---------------------------------------------------------------------------
BROWSE_PANEL = " ".join([
    f"QWidget#browsePanel {{ background-color: {COLOR_BG}; "
    f"border: 1px solid {COLOR_BORDER}; }}",
    f"QScrollArea#browseSections {{ background-color: {COLOR_BG}; border: none; }}",
    f"QScrollArea#browseSections > QWidget {{ background-color: {COLOR_BG}; }}",
    f"QWidget#browseSectionsContent {{ background-color: {COLOR_BG}; }}",
    f"QFrame#browseSection {{ background-color: {COLOR_BG}; "
    f"border: none; border-bottom: 1px solid {COLOR_BORDER}; }}",
    # Accordion headers.  Expanded = checked: the active section is the only
    # one with a body; its title is plain, the collapsed ones carry their
    # summary ("Folder: Current", "Tag: any", ...).
    f"QPushButton#browseSectionHeader {{ color: {COLOR_TEXT}; "
    f"background-color: {COLOR_BG}; border: none; border-radius: 0px; "
    "text-align: left; text-decoration: none; padding: 8px 8px; "
    "font-weight: bold; }",
    f"QPushButton#browseSectionHeader:hover {{ "
    f"background-color: rgba(24, 104, 173, 70); }}",
    f"QPushButton#browseSectionHeader:checked {{ color: {COLOR_HOVER}; "
    f"background-color: rgba(24, 104, 173, 45); }}",
    # Current / Any / Browse: only the background marks the pressed one.
    f"QPushButton#browseModeButton {{ color: {COLOR_TEXT}; "
    f"background-color: {COLOR_BG}; border: 1px solid {COLOR_BORDER}; "
    "border-radius: 3px; padding: 4px 10px; text-decoration: none; }",
    f"QPushButton#browseModeButton:hover {{ "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QPushButton#browseModeButton:checked {{ "
    f"background-color: {COLOR_BORDER}; "
    f"border-color: {COLOR_BORDER_ACTIVE}; color: {COLOR_TEXT}; }}",
    # Fixed footer with Apply / Hide.
    f"QFrame#browseFooter {{ background-color: {COLOR_BG}; "
    f"border: none; border-top: 1px solid {COLOR_BORDER}; }}",
    "QPushButton#browseApplyButton, QPushButton#browseHideButton { "
    "text-decoration: none; }",
    # Dark scrollbar for the section area.
    f"QScrollArea#browseSections QScrollBar:vertical {{ "
    f"background-color: {COLOR_BG}; width: 10px; margin: 0px; "
    "border: none; }",
    f"QScrollArea#browseSections QScrollBar::handle:vertical {{ "
    f"background-color: {COLOR_BORDER}; min-height: 24px; "
    "border-radius: 4px; }",
    "QScrollArea#browseSections QScrollBar::add-line:vertical, "
    "QScrollArea#browseSections QScrollBar::sub-line:vertical { "
    "height: 0px; }",
    "QScrollArea#browseSections QScrollBar::add-page:vertical, "
    "QScrollArea#browseSections QScrollBar::sub-page:vertical { "
    "background: transparent; }",
])

# ---------------------------------------------------------------------------
# Tag Explorer panel (non-modal panel at the left edge, default key G)
# ---------------------------------------------------------------------------
TAG_EXPLORER_PANEL = " ".join([
    f"QWidget#tagExplorerPanel {{ background-color: {COLOR_BG}; "
    f"border: 1px solid {COLOR_BORDER}; }}",
    # Recent / Popular / Alphabetical: only the background marks the
    # pressed one (same look as the Browse panel's Current/Any/Browse).
    f"QPushButton#tagExplorerModeButton {{ color: {COLOR_TEXT}; "
    f"background-color: {COLOR_BG}; border: 1px solid {COLOR_BORDER}; "
    "border-radius: 3px; padding: 4px 10px; text-decoration: none; }",
    f"QPushButton#tagExplorerModeButton:hover {{ "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QPushButton#tagExplorerModeButton:checked {{ "
    f"background-color: {COLOR_BORDER}; "
    f"border-color: {COLOR_BORDER_ACTIVE}; color: {COLOR_TEXT}; }}",
    f"QFrame#tagExplorerFooter {{ background-color: {COLOR_BG}; "
    f"border: none; border-top: 1px solid {COLOR_BORDER}; }}",
    "QWidget#tagExplorerPanel QPushButton { text-decoration: none; }",
    f"QListWidget#tagExplorerList {{ background-color: {COLOR_BG}; "
    f"border: 1px solid {COLOR_BORDER}; border-radius: 3px; }}",
    f"QListWidget#tagExplorerList:focus {{ "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
])

# ---------------------------------------------------------------------------
# Folder selector (Relative / Favourites / History tabs + list + path)
# ---------------------------------------------------------------------------
FOLDER_SELECTOR = " ".join([
    "QTabBar#folderSelectorTabs { background: transparent; }",
    f"QTabBar#folderSelectorTabs::tab {{ color: {COLOR_TEXT}; "
    f"background-color: {COLOR_BG}; border: 1px solid {COLOR_BORDER}; "
    "padding: 3px 8px; }",
    f"QTabBar#folderSelectorTabs::tab:selected {{ "
    f"background-color: {COLOR_BORDER}; "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
    f"QTabBar#folderSelectorTabs::tab:hover {{ "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
])

# ---------------------------------------------------------------------------
# File Info Panel (non-modal panel at the right edge of the main window)
# ---------------------------------------------------------------------------
FILE_INFO_PANEL = " ".join([
    f"QWidget#fileInfoPanel {{ background-color: {COLOR_BG}; "
    f"border: 1px solid {COLOR_BORDER}; }}",
    f"QScrollArea#fileInfoScroll {{ background-color: {COLOR_BG}; "
    "border: none; }",
    f"QScrollArea#fileInfoScroll > QWidget {{ background-color: {COLOR_BG}; }}",
    f"QWidget#fileInfoContent {{ background-color: {COLOR_BG}; }}",
    f"QFrame#fileInfoFooter {{ background-color: {COLOR_BG}; "
    f"border: none; border-top: 1px solid {COLOR_BORDER}; }}",
    # Group boxes normally drop the border of lists inside them; the tag
    # lists are the main content here, so keep their frame.
    f"QGroupBox#fileInfoTagsGroup QListWidget {{ "
    f"background-color: {COLOR_BG}; border: 1px solid {COLOR_BORDER}; "
    "border-radius: 3px; }",
    f"QGroupBox#fileInfoTagsGroup QListWidget:focus {{ "
    f"border-color: {COLOR_BORDER_ACTIVE}; }}",
    # Real push buttons in this panel should not inherit the underlined
    # link look of the generic dialog stylesheet.
    "QWidget#fileInfoPanel QPushButton { text-decoration: none; }",
    f"QScrollArea#fileInfoScroll QScrollBar:vertical {{ "
    f"background-color: {COLOR_BG}; width: 10px; margin: 0px; "
    "border: none; }",
    f"QScrollArea#fileInfoScroll QScrollBar::handle:vertical {{ "
    f"background-color: {COLOR_BORDER}; min-height: 24px; "
    "border-radius: 4px; }",
    "QScrollArea#fileInfoScroll QScrollBar::add-line:vertical, "
    "QScrollArea#fileInfoScroll QScrollBar::sub-line:vertical { "
    "height: 0px; }",
    "QScrollArea#fileInfoScroll QScrollBar::add-page:vertical, "
    "QScrollArea#fileInfoScroll QScrollBar::sub-page:vertical { "
    "background: transparent; }",
])
