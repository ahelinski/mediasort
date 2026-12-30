"""Helpers for matching QKeyEvent/QMouseEvent instances against configurable
button strings.

Each action in settings.json maps to a LIST of one or more trigger
strings, e.g.:

    "quit": ["Escape"]
    "toggle_pause": ["Space", "MouseLeft"]

A trigger string is either:
  * a keyboard shortcut in Qt's portable-text format, e.g. "Right",
    "Space", "Alt+C", "Ctrl+D";
  * a mouse button name: "MouseLeft", "MouseRight", "MouseMiddle",
    "MouseBack", "MouseForward" - optionally prefixed with keyboard
    modifiers, e.g. "Ctrl+MouseLeft".

For backward compatibility, a bare string (instead of a list containing
one string) is also accepted everywhere a trigger list is expected.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QKeyEvent, QKeySequence, QMouseEvent, QShortcut, QWheelEvent,
)

_MODIFIER_KEYS = (
    Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr
)

_MOUSE_BUTTONS = {
    "mouseleft": Qt.LeftButton,
    "mouseright": Qt.RightButton,
    "mousemiddle": Qt.MiddleButton,
    "mouseback": Qt.BackButton,
    "mouseforward": Qt.ForwardButton,
}

_MODIFIER_NAMES = {
    "ctrl": Qt.ControlModifier,
    "control": Qt.ControlModifier,
    "alt": Qt.AltModifier,
    "shift": Qt.ShiftModifier,
    "meta": Qt.MetaModifier,
}

_WHEEL_TRIGGERS = {
    "mousewheelup",
    "mousewheeldown",
}




def event_to_string(event) -> str:
    """Convert a QKeyEvent (key + modifiers) into a canonical shortcut string."""
    key = event.key()
    if key in _MODIFIER_KEYS:
        return ""
    try:
        # Qt6 style: QKeyEvent.keyCombination() -> QKeyCombination
        seq = QKeySequence(event.keyCombination())
    except AttributeError:
        seq = QKeySequence(int(event.modifiers()) | key)
    return seq.toString(QKeySequence.PortableText)


def _is_mouse_trigger(trigger: str) -> bool:
    last = trigger.split("+")[-1].strip().lower()
    return last in _MOUSE_BUTTONS

def _is_mouse_wheel(trigger: str) -> bool:
    last = trigger.split("+")[-1].strip().lower()
    return last in _WHEEL_TRIGGERS

def _matches_mouse(event, trigger: str) -> bool:
    if not isinstance(event, QMouseEvent):
        return False
    parts = [p.strip() for p in trigger.split("+")]
    button = _MOUSE_BUTTONS.get(parts[-1].lower())
    if button is None or event.button() != button:
        return False
    required_mods = Qt.NoModifier
    for mod_name in parts[:-1]:
        required_mods |= _MODIFIER_NAMES.get(mod_name.lower(), Qt.NoModifier)
    return event.modifiers() == required_mods

def _matches_wheel(event, trigger: str) -> bool:
    if not isinstance(event, QWheelEvent):
        return False

    parts = [p.strip() for p in trigger.split("+")]
    direction = parts[-1].lower()
    if direction not in _WHEEL_TRIGGERS:
        return False

    required_mods = Qt.NoModifier
    for mod_name in parts[:-1]:
        required_mods |= _MODIFIER_NAMES.get(mod_name.lower(), Qt.NoModifier)

    delta = event.angleDelta().y()
    return (
        event.modifiers() == required_mods
        and ((direction == "mousewheelup" and delta > 0)
             or (direction == "mousewheeldown" and delta < 0))
    )


def _matches_key(event, trigger: str) -> bool:
    if not isinstance(event, QKeyEvent):
        return False
    ev_str = event_to_string(event)
    if not ev_str:
        return False
    # Normalize both sides through QKeySequence's canonical text form, so
    # spelling variants accepted by Qt (e.g. "Escape" vs "Esc") are treated
    # as equivalent instead of relying on a naive string comparison.
    normalized_config = QKeySequence(trigger).toString(QKeySequence.PortableText)
    if not normalized_config:
        return False
    return ev_str.strip().lower() == normalized_config.strip().lower()


def matches(event, trigger: str) -> bool:
    """Return True if `event` matches a single trigger string (keyboard or mouse)."""
    if not trigger:
        return False
    if _is_mouse_trigger(trigger):
        return _matches_mouse(event, trigger)
    if _is_mouse_wheel(trigger):
        return _matches_wheel(event, trigger)
    return _matches_key(event, trigger)


def matches_any(event, triggers) -> bool:
    """Return True if `event` matches any of the given trigger(s).

    `triggers` may be a single string or a list of strings, so both plain
    single-shortcut settings and multi-shortcut settings work the same way.
    """
    if not triggers:
        return False
    if isinstance(triggers, str):
        triggers = [triggers]
    return any(matches(event, t) for t in triggers)

def matching_trigger(event, triggers) -> str:
    """Return True if `event` matches any of the given trigger(s).

    `triggers` may be a single string or a list of strings, so both plain
    single-shortcut settings and multi-shortcut settings work the same way.
    """
    if not triggers:
        return False
    if isinstance(triggers, str):
        triggers = [triggers]
    for t in triggers:
        if matches(event, t):
            return t
    return None


def shortcut_label(triggers, default=None) -> str:
    """Return the first trigger from `triggers` (a list or a single
    string), formatted for display in UI texts (e.g. "Alt+C", "Esc",
    "Enter").  Falls back to `default` (also a list or single string)
    when `triggers` is empty.  Used to fill shortcut placeholders in
    translated strings, so button labels and hints always show the
    currently configured key of an action instead of a hardcoded one.
    """
    def pick(t):
        if not t:
            return None
        return t[0] if isinstance(t, list) else t

    trigger = pick(triggers) or pick(default)
    if not trigger:
        return ""
    # Mouse / wheel triggers are not representable as key names - show the
    # configured name verbatim.
    if _is_mouse_trigger(trigger) or _is_mouse_wheel(trigger):
        return trigger
    try:
        seq = QKeySequence(trigger)
        text = seq.toString(QKeySequence.PortableText)
        if text:
            # Keyboard-label friendly: the key is printed "Enter" even
            # though Qt's portable name for it is "Return".
            return text.replace("Return", "Enter")
    except (TypeError, ValueError):
        pass
    return trigger


def install_shortcuts(parent, triggers, callback,
                      context=Qt.WindowShortcut):
    """Create QShortcut objects for the keyboard triggers of an action.

    Unlike matches_any(), these are handled by Qt before the focused widget
    receives the key, so the action works independent of the focused control.
    The default context is window-wide; callers that only own a subtree of
    focus can pass Qt.WidgetWithChildrenShortcut.  Mouse/wheel triggers are
    skipped because QShortcut only supports keyboard sequences.
    """
    if not triggers:
        return []
    if isinstance(triggers, str):
        triggers = [triggers]
    shortcuts = []
    seen = set()
    for trigger in triggers:
        trigger = str(trigger).strip()
        if not trigger or trigger in seen:
            continue
        seen.add(trigger)
        if _is_mouse_trigger(trigger) or _is_mouse_wheel(trigger):
            continue
        sequence = QKeySequence(trigger)
        if sequence.isEmpty():
            continue
        shortcut = QShortcut(sequence, parent)
        shortcut.setContext(context)
        shortcut.setAutoRepeat(False)
        shortcut.activated.connect(callback)
        shortcuts.append(shortcut)
    return shortcuts
