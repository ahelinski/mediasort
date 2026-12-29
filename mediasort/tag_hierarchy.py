"""Branching tags: dot-separated tag paths.

A tag name may be a path of levels - ``"Projekt A.Test 1.Case 1"``.  The
hierarchy is *derived* from the stored flat name; nothing about it needs to
be stored.  A lookup for a path covers that path itself and everything below
it (``"Projekt A"`` -> the tag itself plus ``"Projekt A.Test 1"``,
``"Projekt A.Test 1.Case 1"``, ...), segment-wise and without regard to
letter case.  A lookup is always anchored at the root: ``"Test 1"`` is not a
path by itself and matches nothing.

Each level is trimmed, empty segments are ignored; the *path key* is the
case-folded segments joined with a single dot and is what the database keeps
in ``tags.name_key`` for case-insensitive identity.
"""


def segments(name):
    """Trimmed, non-empty path segments of a tag name."""
    return [part.strip() for part in str(name or "").split(".") if part.strip()]


def path_key(name):
    """Case-insensitive identity of a tag path (``"A . b"`` -> ``"a.b"``)."""
    return ".".join(part.casefold() for part in segments(name))


def is_under(name, prefix):
    """True when `name` is `prefix` itself or a descendant of it, compared
    segment-wise and case-insensitively."""
    key = path_key(name)
    prefix_key = path_key(prefix)
    if not key or not prefix_key:
        return False
    return key == prefix_key or key.startswith(prefix_key + ".")


def suffix_after(name, prefix):
    """The segment suffix of `name` below `prefix`, or None when `name` is
    not under it.  Uses the stored spelling of the segments."""
    parts = segments(name)
    prefix_parts = segments(prefix)
    if not prefix_parts or len(parts) < len(prefix_parts):
        return None
    if ".".join(part.casefold() for part in parts[:len(prefix_parts)]) != path_key(prefix):
        return None
    return parts[len(prefix_parts):]


def suggest(text, names):
    """Autocomplete candidates for the text typed so far.

    Returns a list of ``(display, replacement)`` pairs.  Everything before
    the last dot is the path already chosen, the text after it is the
    beginning of the next segment; only the **next** level is suggested.
    ``display`` is that next segment (``"Test 1"``), ``replacement`` is the
    full text the field becomes when the suggestion is picked
    (``"Projekt A.Test 1"``).  Segments stored in `names` keep their
    spelling; matching is case-insensitive.
    """
    raw = str(text or "")
    head, dot, typed = raw.rpartition(".")
    if not dot:
        head, typed = "", raw
    head_parts = segments(head)
    depth = len(head_parts)
    head_key = ".".join(part.casefold() for part in head_parts)
    typed_key = typed.strip().casefold()

    found = {}
    for name in names:
        parts = segments(name)
        if len(parts) <= depth:
            continue
        if depth:
            prefix_key = ".".join(part.casefold() for part in parts[:depth])
            if prefix_key != head_key:
                continue
        segment = parts[depth]
        key = segment.casefold()
        if typed_key and not key.startswith(typed_key):
            continue
        if key not in found:
            full = ".".join(parts[:depth] + [segment])
            found[key] = (segment, full)
    return [found[key] for key in sorted(found)]


def tree_names(names):
    """Every path in `names` plus all its intermediate levels (the "virtual"
    ancestors), case-insensitively de-duplicated.  The stored spelling wins
    for a path that exists as a real tag, otherwise the first spelling seen
    (in the order of `names`) is used.  Returned sorted case-insensitively."""
    nodes = {}
    for name in names:
        parts = segments(name)
        for depth in range(1, len(parts) + 1):
            key = ".".join(part.casefold() for part in parts[:depth])
            path = ".".join(parts[:depth])
            real = depth == len(parts)
            node = nodes.get(key)
            if node is None:
                nodes[key] = [path, real]
            elif real:
                node[0] = path
                node[1] = True
    return [nodes[key][0] for key in sorted(nodes)]
