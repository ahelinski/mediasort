"""File-list construction for the Browse panel.

These helpers are deliberately free of widgets: they turn a folder choice or
the tags database into a list of ``(path, kind)`` items and apply the chosen
sort order.  The panel's Apply handler combines them with the timestamp/
selection state of the main window.
"""
import os
from pathlib import Path

from .file_scanner import (
    kind_for_path, scan_media, scan_media_recursive,
)


def _extension_lists(settings):
    image_exts = settings.get("image_extensions", default=[])
    video_exts = settings.get("video_extensions", default=[])
    return image_exts, video_exts


def folder_media_items(folder, include_subfolders, settings):
    """Return media items found in ``folder`` (optionally recursive)."""
    if not folder:
        return []
    try:
        folder_path = Path(folder).expanduser().resolve()
    except OSError:
        return []
    if not folder_path.is_dir():
        return []

    image_exts, video_exts = _extension_lists(settings)
    if include_subfolders:
        depth = settings.get("browse_subfolder_depth", default=1)
        try:
            depth = max(0, int(depth))
        except (TypeError, ValueError):
            depth = 1
        return scan_media_recursive(
            str(folder_path), image_exts, video_exts, max_depth=depth
        )
    return scan_media(str(folder_path), image_exts, video_exts)


def database_media_items(tags_db, settings):
    """Return every media file known to the tags database.

    The database is the only source here - no disk scan is performed for the
    "Any" folder choice.
    """
    image_exts, video_exts = _extension_lists(settings)
    items = []
    for path in tags_db.all_files():
        kind = kind_for_path(path, image_exts, video_exts)
        if kind is not None:
            items.append((path, kind))
    return items


def media_items_for_mode(folder_mode, folder_path, include_subfolders,
                         tags_db, settings):
    """Build the base list for the panel's Current/Any/Browse choice."""
    if folder_mode == "any":
        return database_media_items(tags_db, settings)
    return folder_media_items(folder_path, include_subfolders, settings)


def filter_media_items_by_tags(items, tags, tag_match, tags_db,
                               min_score=None):
    """Restrict ``items`` to files matching the selected tags.

    An empty selection leaves the list untouched.  A selected tag covers
    its whole subtree.  ``tag_match == "and"`` requires every selected tag;
    anything else takes the union (OR).

    With ``min_score``, each selected tag only counts for a file when at
    least one of its occurrences (whole-file or timestamp) reaches that
    score.  The AND/OR rule is then applied to those qualifying tag sets.
    """
    if not tags:
        return list(items)
    if min_score is None:
        tag_sets = [set(tags_db.files_for_tag(name)) for name in tags]
    else:
        tag_sets = []
        for name in tags:
            scores = tags_db.max_tag_scores(name)
            tag_sets.append({
                path for path, score in scores.items()
                if int(score) >= int(min_score)
            })
    if not tag_sets:
        return []
    if tag_match == "and":
        matching = set.intersection(*tag_sets)
    else:
        matching = set.union(*tag_sets)
    return [item for item in items if item[0] in matching]


def tag_scores_for_files(items, tags, tags_db):
    """Highest score among the selected tags for every file in ``items``.

    A selected parent tag includes its whole subtree.  This is the score
    used by the "Tag score" sort order.
    """
    if not tags:
        return {}
    wanted = {path for path, _kind in items}
    scores = {}
    for name in tags:
        for path, score in tags_db.max_tag_scores(name).items():
            if path not in wanted:
                continue
            score = int(score)
            if path not in scores or score > scores[path]:
                scores[path] = score
    return scores


def tag_timestamp_starts(items, tags, tags_db, min_score=None):
    """First timestamp per video among all selected tags.

    Whole-file entries are deliberately ignored, so a tag that exists both
    as a whole-file and a timestamp tag starts the video at the timestamp.
    ``min_score`` applies to the timestamp entries when the score filter is
    active.  Selected parent tags include their subtrees.
    """
    videos = {path for path, kind in items if kind == "video"}
    first = {}
    if not tags:
        return first
    for name in tags:
        for path, ts, score in tags_db.instances_for_tag_scored(name):
            if path not in videos or ts is None:
                continue
            if min_score is not None and int(score) < int(min_score):
                continue
            ts = int(ts)
            if path not in first or ts < first[path]:
                first[path] = ts
    return first


def _name_key(path):
    return (os.path.basename(path).lower(), path.lower())


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _score(scores, path):
    try:
        return int(scores.get(path, 0))
    except (TypeError, ValueError):
        return 0


def sort_media_items(items, sort_by="name", scores=None):
    """Return ``items`` ordered by name, size (largest first) or tag score.

    ``scores`` maps a file path to its tag score and is only consulted for
    the "score" order.  Ties fall back to the file name and full path so the
    resulting order is deterministic.
    """
    if sort_by == "size":
        return sorted(items, key=lambda item: (-_size(item[0]), *_name_key(item[0])))
    if sort_by == "score" and scores:
        return sorted(
            items,
            key=lambda item: (-_score(scores, item[0]), *_name_key(item[0])),
        )
    return sorted(items, key=lambda item: _name_key(item[0]))
