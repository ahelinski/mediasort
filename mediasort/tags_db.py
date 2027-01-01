"""Local SQLite database for the Tags Library feature.

Stores tags and their assignments to files - either a whole-file
assignment, or a "timestamp tag" pinned to a specific second of a video.
A tag is a short string (validated/truncated to MAX_TAG_LENGTH elsewhere,
but also enforced here as a safety net).

Schema:
  tags(id, name UNIQUE, name_key, last_assigned_at, last_viewed_at)
      last_assigned_at drives the "recently assigned tags" list used by
      the assign-tag dialog; last_viewed_at drives the "recently viewed
      tags" list used by the browse-by-tag dialog.
      name_key is the case-insensitive identity of the tag path (see
      tag_hierarchy): segments trimmed and case-folded, joined with a
      single dot. It has a UNIQUE index, so "Projekt A" and "PROJEKT A"
      can never coexist as two tags - the first spelling is reused. Tag
      names are branching paths ("Projekt A.Test 1.Case 1"): lookups and
      listings cover the whole subtree below a path, while the hierarchy
      itself is derived and needs no extra tables.
  tag_assignments(id, tag_id, file_path, timestamp_sec, created_at, score)
      timestamp_sec is WHOLE_FILE_MARKER (-1) for a whole-file tag, or a
      non-negative integer second for a video-timestamp tag. Note: NULL
      can't be used for this because SQL UNIQUE constraints treat every
      NULL as distinct from every other NULL, which would silently defeat
      the "don't add the same tag twice" requirement for whole-file tags.
      The UNIQUE constraint on (tag_id, file_path, timestamp_sec) is what
      makes assigning the same tag twice a silent no-op instead of an
      error.
      score is the entry's rating (default 0); one score belongs to one
      entry, i.e. to a tag on one file - or, for a timestamp tag, to one
      second of that file. It powers the "+"/"-" buttons of the tag
      windows and the Browse panel's sort/filter by tag score.
"""
import csv
import errno
import sqlite3
import time
from pathlib import Path
from typing import Self

from .i18n import tr_plural
from .app_log import log_exception
from . import tag_hierarchy

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = APP_DIR / "tags.db"

MAX_TAG_LENGTH = 32
WHOLE_FILE_MARKER = -1
MAX_FILES_FOR_TAG_COUNTS = 500


def _path_status(path):
    """Classify a stored file path for compacting:

      "ok"       - the file exists and is accessible,
      "missing"  - the file (or a parent folder) no longer exists,
      "no_access" - the path cannot be checked because access is denied
                   or the path itself is malformed - the user should
                   decide what to do with its entries.
    """
    try:
        Path(path).stat()
        return "ok"
    except FileNotFoundError:
        return "missing"
    except OSError as e:
        # A path component is not a directory - the file cannot exist.
        if e.errno == errno.ENOTDIR:
            return "missing"
        return "no_access"
    except (TypeError, ValueError):
        return "no_access"


class TagsDatabase:
    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                name_key TEXT,
                last_assigned_at REAL DEFAULT 0,
                last_viewed_at REAL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS tag_assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                file_path TEXT NOT NULL,
                timestamp_sec INTEGER NOT NULL DEFAULT -1,
                created_at REAL DEFAULT 0,
                score INTEGER NOT NULL DEFAULT 0,
                UNIQUE(tag_id, file_path, timestamp_sec)
            );
            CREATE INDEX IF NOT EXISTS idx_assignments_file ON tag_assignments(file_path);
            CREATE INDEX IF NOT EXISTS idx_assignments_tag ON tag_assignments(tag_id);
            """
        )
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self):
        """Add columns introduced after the first release to an existing
        database file (CREATE TABLE IF NOT EXISTS never alters it)."""
        columns = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(tag_assignments)")
        }
        if "score" not in columns:
            self.conn.execute(
                "ALTER TABLE tag_assignments ADD COLUMN score INTEGER NOT NULL DEFAULT 0"
            )
        tag_columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(tags)")
        }
        if "name_key" not in tag_columns:
            self.conn.execute("ALTER TABLE tags ADD COLUMN name_key TEXT")
        self._migrate_tag_keys()
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_name_key ON tags(name_key)"
        )

    def _migrate_tag_keys(self):
        """Fill ``name_key`` and merge tags that differed only in letter
        case.  A merged group keeps the lowercase spelling; the entries of
        the other spellings are moved into it (identical entries merge,
        the higher score wins) and the redundant tag rows are removed."""
        rows = self.conn.execute(
            "SELECT id, name, name_key, last_assigned_at, last_viewed_at "
            "FROM tags ORDER BY id"
        ).fetchall()
        groups = {}
        for row in rows:
            groups.setdefault(self.tag_key(row["name"]), []).append(row)
        for key, group in groups.items():
            if len(group) == 1:
                row = group[0]
                if row["name_key"] != key:
                    self.conn.execute(
                        "UPDATE tags SET name_key = ? WHERE id = ?", (key, row["id"])
                    )
                continue
            canonical = group[0]
            canonical_id = canonical["id"]
            last_assigned = max((r["last_assigned_at"] or 0.0) for r in group)
            last_viewed = max((r["last_viewed_at"] or 0.0) for r in group)
            for other in group[1:]:
                self._merge_tag_row_into(canonical_id, other["id"])
                self.conn.execute("DELETE FROM tags WHERE id = ?", (other["id"],))
            lowered = self.normalize_tag(canonical["name"]).lower()
            self.conn.execute(
                "UPDATE tags SET name = ?, name_key = ?, last_assigned_at = ?, "
                "last_viewed_at = ? WHERE id = ?",
                (lowered, key, last_assigned, last_viewed, canonical_id),
            )
        self.conn.commit()

    # -- helpers ----------------------------------------------------------
    @staticmethod
    def normalize_tag(text):
        """Trim and truncate a tag to MAX_TAG_LENGTH.

        Spaces inside a segment are preserved; the segments of a branching
        path are trimmed and empty segments are dropped, so
        "Projekt A . Test 1" becomes "Projekt A.Test 1"."""
        name = ".".join(tag_hierarchy.segments(text))
        return name[:MAX_TAG_LENGTH].rstrip(".")

    @staticmethod
    def tag_key(name):
        """Case-insensitive identity of a tag path (the ``name_key`` column)."""
        return tag_hierarchy.path_key(name)

    @staticmethod
    def _to_db_timestamp(timestamp_sec):
        return WHOLE_FILE_MARKER if timestamp_sec is None else int(timestamp_sec)

    @staticmethod
    def _from_db_timestamp(db_value):
        return None if db_value == WHOLE_FILE_MARKER else db_value

    def _find_tag_id(self, name):
        cur = self.conn.execute(
            "SELECT id FROM tags WHERE name_key = ?", (self.tag_key(name),)
        )
        row = cur.fetchone()
        return row["id"] if row else None

    def _get_or_create_tag(self, name):
        name = self.normalize_tag(name)
        tag_id = self._find_tag_id(name)
        if tag_id is not None:
            return tag_id
        cur = self.conn.execute(
            "INSERT INTO tags(name, name_key) VALUES (?, ?)",
            (name, self.tag_key(name)),
        )
        self.conn.commit()
        return cur.lastrowid

    def _subtree_tag_ids(self, name):
        """Ids of `name` and every stored tag below it (segment-wise,
        case-insensitive)."""
        key = self.tag_key(name)
        if not key:
            return []
        pattern = (
            key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            + ".%"
        )
        cur = self.conn.execute(
            "SELECT id FROM tags WHERE name_key = ? OR name_key LIKE ? ESCAPE '\\'",
            (key, pattern),
        )
        return [row["id"] for row in cur.fetchall()]

    def _merge_tag_row_into(self, target_id, source_id):
        """Move every assignment of tag row `source_id` into `target_id`,
        merging entries that already exist (the higher score wins).
        Returns ``(moved, dropped)``."""
        moved = self.conn.execute(
            "UPDATE OR IGNORE tag_assignments SET tag_id = ? WHERE tag_id = ?",
            (target_id, source_id),
        ).rowcount
        conflicts = self.conn.execute(
            "SELECT s.score AS score, t.id AS target_row_id, t.score AS target_score "
            "FROM tag_assignments s JOIN tag_assignments t "
            "  ON t.tag_id = ? AND t.file_path = s.file_path "
            " AND t.timestamp_sec = s.timestamp_sec "
            "WHERE s.tag_id = ?",
            (target_id, source_id),
        ).fetchall()
        for conflict in conflicts:
            if int(conflict["score"]) > int(conflict["target_score"]):
                self.conn.execute(
                    "UPDATE tag_assignments SET score = ? WHERE id = ?",
                    (int(conflict["score"]), conflict["target_row_id"]),
                )
        dropped = self.conn.execute(
            "DELETE FROM tag_assignments WHERE tag_id = ?", (source_id,)
        ).rowcount
        return moved, dropped

    # -- assignment ---------------------------------------------------------
    def assign_tag(self, name, file_path, timestamp_sec=None, score=0):
        """Assign `name` to `file_path` (whole file if timestamp_sec is
        None, otherwise that second of a video). Returns True if a new
        assignment was created, False if it already existed (silent, not
        an error) or the tag name was empty. ``score`` is the initial score
        of the entry (used by the CSV import)."""
        name = self.normalize_tag(name)
        if not name:
            return False
        tag_id = self._get_or_create_tag(name)
        now = time.time()
        db_ts = self._to_db_timestamp(timestamp_sec)
        try:
            self.conn.execute(
                "INSERT INTO tag_assignments(tag_id, file_path, timestamp_sec, created_at, score) "
                "VALUES (?, ?, ?, ?, ?)",
                (tag_id, str(file_path), db_ts, now, int(score)),
            )
        except sqlite3.IntegrityError:
            return False
        self.conn.execute("UPDATE tags SET last_assigned_at = ? WHERE id = ?", (now, tag_id))
        self.conn.commit()
        return True

    # -- scores -----------------------------------------------------------
    def score_for(self, name, file_path, timestamp_sec=None):
        """Return the score of one entry (0 when it does not exist)."""
        tag_id = self._find_tag_id(self.normalize_tag(name))
        if tag_id is None:
            return 0
        row = self.conn.execute(
            "SELECT score FROM tag_assignments "
            "WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
            (tag_id, str(file_path), self._to_db_timestamp(timestamp_sec)),
        ).fetchone()
        return int(row["score"]) if row else 0

    def change_score(self, name, file_path, timestamp_sec, delta):
        """Add ``delta`` to one entry's score and return the new score.

        Returns None when there is no such entry (the "+"/"-" buttons only
        exist for entries that do)."""
        tag_id = self._find_tag_id(self.normalize_tag(name))
        if tag_id is None:
            return None
        cursor = self.conn.execute(
            "UPDATE tag_assignments SET score = score + ? "
            "WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
            (int(delta), tag_id, str(file_path), self._to_db_timestamp(timestamp_sec)),
        )
        if cursor.rowcount == 0:
            return None
        self.conn.commit()
        return self.score_for(name, file_path, timestamp_sec)

    def max_tag_scores(self, name):
        """Return ``{file_path: highest_score}`` for `name` and every tag
        below it (whole-file and timestamp entries alike) - used by the
        Browse panel's "sort/filter by tag score" options."""
        ids = self._subtree_tag_ids(self.normalize_tag(name))
        if not ids:
            return {}
        placeholders = ",".join("?" * len(ids))
        cursor = self.conn.execute(
            f"SELECT file_path, MAX(score) AS score FROM tag_assignments "
            f"WHERE tag_id IN ({placeholders}) GROUP BY file_path",
            ids,
        )
        return {row["file_path"]: int(row["score"]) for row in cursor.fetchall()}

    def remove_tag(self, name, file_path, timestamp_sec=None):
        name = self.normalize_tag(name)
        tag_id = self._find_tag_id(name)
        if tag_id is None:
            return
        db_ts = self._to_db_timestamp(timestamp_sec)
        self.conn.execute(
            "DELETE FROM tag_assignments WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
            (tag_id, str(file_path), db_ts),
        )
        self.conn.commit()

    def remove_tag_from_files(self, tag: str, files: list[str]):
        for file in files:
            self.remove_tag(tag, file)

    def move_entry(self, name, file_path, timestamp_sec, new_name, new_timestamp_sec):
        """Move ONE entry (tag + file + timestamp) to a new name and/or
        timestamp, keeping its score.

        Used by the tag editor form: renaming a tag or changing
        its time must not reset its rating. When an entry with the new
        name/time already exists on that file, the two are merged and the
        higher score is kept.

        Returns the resulting score of the destination entry, or None when
        the source entry does not exist (or a name is empty).
        """
        name = self.normalize_tag(name)
        new_name = self.normalize_tag(new_name)
        if not name or not new_name:
            return None
        source_id = self._find_tag_id(name)
        if source_id is None:
            return None
        old_ts = self._to_db_timestamp(timestamp_sec)
        row = self.conn.execute(
            "SELECT id, score FROM tag_assignments "
            "WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
            (source_id, str(file_path), old_ts),
        ).fetchone()
        if row is None:
            return None
        score = int(row["score"])
        new_ts = self._to_db_timestamp(new_timestamp_sec)
        if name == new_name and old_ts == new_ts:
            return score
        target_id = self._get_or_create_tag(new_name)
        try:
            self.conn.execute(
                "UPDATE tag_assignments SET tag_id = ?, timestamp_sec = ? WHERE id = ?",
                (target_id, new_ts, row["id"]),
            )
        except sqlite3.IntegrityError:
            # The destination entry already exists: merge into it, keeping
            # the higher score, then drop the moved row.
            existing = self.conn.execute(
                "SELECT id, score FROM tag_assignments "
                "WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
                (target_id, str(file_path), new_ts),
            ).fetchone()
            if existing is not None and int(existing["score"]) < score:
                self.conn.execute(
                    "UPDATE tag_assignments SET score = ? WHERE id = ?",
                    (score, existing["id"]),
                )
            self.conn.execute("DELETE FROM tag_assignments WHERE id = ?", (row["id"],))
        self.conn.execute(
            "UPDATE tags SET last_assigned_at = MAX(last_assigned_at, ?) WHERE id = ?",
            (time.time(), target_id),
        )
        self.conn.commit()
        return self.score_for(new_name, file_path, new_timestamp_sec)

    # -- queries ----------------------------------------------------------
    def all_assignments(self):
        """Return ``[(file_path, tag_name, timestamp_sec_or_None, score), ...]``
        for every assignment in the database, ordered by file, then timestamp,
        then tag name (used by the folder export)."""
        cursor = self.conn.execute(
            """
            SELECT a.file_path AS path, t.name AS name, a.timestamp_sec AS ts,
                   a.score AS score
            FROM tag_assignments a JOIN tags t ON t.id = a.tag_id
            ORDER BY a.file_path COLLATE NOCASE ASC, a.timestamp_sec ASC,
                     t.name COLLATE NOCASE ASC
            """
        )
        return [
            (row["path"], row["name"], self._from_db_timestamp(row["ts"]), int(row["score"]))
            for row in cursor.fetchall()
        ]

    def file_tags_scored(self, file_path):
        """Return ``[(tag_name, timestamp_sec_or_None, score), ...]`` for a
        file, oldest assignment first (same order as file_tags)."""
        cur = self.conn.execute(
            """
            SELECT t.name AS name, a.timestamp_sec AS ts, a.score AS score
            FROM tag_assignments a JOIN tags t ON t.id = a.tag_id
            WHERE a.file_path = ?
            ORDER BY a.created_at ASC
            """,
            (str(file_path),),
        )
        return [
            (r["name"], self._from_db_timestamp(r["ts"]), int(r["score"]))
            for r in cur.fetchall()
        ]

    def file_tags(self, file_path):
        """Return [(tag_name, timestamp_sec_or_None), ...] for a file,
        oldest assignment first."""
        return [(name, ts) for name, ts, _score in self.file_tags_scored(file_path)]

    def file_has_tag(self, name, file_path):
        """True if `file_path` has `name` assigned at the whole-file level
        (used for the 'v' checkmark in the assign-tag dialog)."""
        name = self.normalize_tag(name)
        tag_id = self._find_tag_id(name)
        if tag_id is None:
            return False
        cur = self.conn.execute(
            "SELECT 1 FROM tag_assignments WHERE tag_id = ? AND file_path = ? AND timestamp_sec = ?",
            (tag_id, str(file_path), WHOLE_FILE_MARKER),
        )
        return cur.fetchone() is not None

    # -- cutting support ---------------------------------------------------
    def copy_timestamp_tags_to_fragment(self, source_path, target_path,
                                        start_ms, end_ms):
        """Copy the source's *timestamp* tags that fall inside a cut-out
        fragment to the fragment's new file, with their times shifted by the
        fragment's start.

        A tag on second ``ts`` of the source is copied when its point in
        time lies inside the half-open fragment range
        ``[start_ms, end_ms)`` - i.e. ``start_ms <= ts*1000 < end_ms``. Its
        new second in the fragment file is the nearest integer second of
        ``ts*1000 - start_ms``. Whole-file tags (``timestamp_sec`` None) are
        deliberately not copied: they describe the whole source file, not a
        fragment of it.

        Existing identical assignments on the target are skipped silently
        (same rule as manual assignment). Returns the number of tags copied.
        """
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            return 0
        copied = 0
        for name, ts, score in self.file_tags_scored(source_path):
            if ts is None:
                continue
            ts_ms = int(ts) * 1000
            if ts_ms < start_ms or ts_ms >= end_ms:
                continue
            shifted_ms = ts_ms - start_ms
            new_ts = int((shifted_ms + 500) // 1000)  # nearest integer second
            new_ts = max(0, new_ts)
            if self.assign_tag(name, str(target_path), new_ts, score=score):
                copied += 1
        return copied

    def recent_assigned_tags(self, limit=50):
        cur = self.conn.execute(
            "SELECT name FROM tags WHERE last_assigned_at > 0 ORDER BY last_assigned_at DESC LIMIT ?",
            (limit,),
        )
        return [r["name"] for r in cur.fetchall()]

    def recent_viewed_tags(self, limit=20):
        cur = self.conn.execute(
            "SELECT name FROM tags WHERE last_viewed_at > 0 ORDER BY last_viewed_at DESC LIMIT ?",
            (limit,),
        )
        return [r["name"] for r in cur.fetchall()]

    def mark_tag_viewed(self, name):
        name = self.normalize_tag(name)
        if not name:
            return
        tag_id = self._get_or_create_tag(name)
        self.conn.execute("UPDATE tags SET last_viewed_at = ? WHERE id = ?", (time.time(), tag_id))
        self.conn.commit()

    def instances_for_tag_scored(self, name):
        """Return ``[(file_path, timestamp_sec_or_None, score), ...]`` for
        every instance of a tag (one row per whole-file or per-timestamp
        assignment), ordered like instances_for_tag."""
        ids = self._subtree_tag_ids(self.normalize_tag(name))
        if not ids:
            return []
        placeholders = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"""
            SELECT a.file_path AS file_path, a.timestamp_sec AS timestamp_sec,
                   a.score AS score
            FROM tag_assignments a JOIN tags t ON t.id = a.tag_id
            WHERE a.tag_id IN ({placeholders})
            ORDER BY a.file_path ASC, a.timestamp_sec ASC, t.name COLLATE NOCASE ASC
            """,
            ids,
        )
        return [
            (r["file_path"], self._from_db_timestamp(r["timestamp_sec"]), int(r["score"]))
            for r in cur.fetchall()
        ]

    def instances_for_tag(self, name):
        """Return [(file_path, timestamp_sec_or_None), ...] for every
        instance of a tag (one row per whole-file or per-timestamp
        assignment), ordered by file path then timestamp so that a
        file-level tag on a video is visited right before its own
        timestamp tags."""
        return [
            (path, ts) for path, ts, _score in self.instances_for_tag_scored(name)
        ]

    @property
    def __class__(self) -> type[Self]:
        return super().__class__

    def instance_count_for_tag(self, name):
        return len(self.instances_for_tag(name))

    def file_timestamps(self, file_path):
        """Return the sorted list of distinct timestamp seconds carrying
        ANY tag (regardless of tag name) on this file - used for the
        "next/previous timestamp" video navigation feature, which jumps
        between every timestamp tag in the current file rather than
        instances of one specific tag."""
        cur = self.conn.execute(
            """
            SELECT DISTINCT timestamp_sec FROM tag_assignments
            WHERE file_path = ? AND timestamp_sec != ?
            ORDER BY timestamp_sec ASC
            """,
            (str(file_path), WHOLE_FILE_MARKER),
        )
        return [r["timestamp_sec"] for r in cur.fetchall()]

    def all_tags(self):
        """Return every known tag name, sorted alphabetically (case
        insensitive) - used by tag fields and tag selectors."""
        cur = self.conn.execute("SELECT name FROM tags ORDER BY name COLLATE NOCASE ASC")
        return [r["name"] for r in cur.fetchall()]

    def all_files(self):
        """Return every distinct file path with at least one tag entry.

        Paths are sorted; the list is the source for the Browse panel's
        "Any" folder choice, which deliberately does not scan the disk.
        """
        cur = self.conn.execute(
            "SELECT DISTINCT file_path FROM tag_assignments "
            "ORDER BY file_path ASC"
        )
        return [r["file_path"] for r in cur.fetchall()]

    def files_for_tag(self, name):
        """Return the sorted list of DISTINCT file paths carrying `name` or
        any tag below it, anywhere (whole-file or any timestamp) - each
        file listed once, regardless of how many timestamp tags it has.
        Used by the Browse panel's tag filtering."""
        ids = self._subtree_tag_ids(self.normalize_tag(name))
        if not ids:
            return []
        placeholders = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"SELECT DISTINCT file_path FROM tag_assignments "
            f"WHERE tag_id IN ({placeholders}) ORDER BY file_path ASC",
            ids,
        )
        return [r["file_path"] for r in cur.fetchall()]

    def tag_tree(self):
        """Return ``[(display_path, direct_entries, subtree_entries, is_real), ...]``
        for every stored tag and every intermediate ("virtual") level,
        sorted case-insensitively by path.

        A virtual node is the prefix of a longer tag (e.g. "Projekt A" when
        only "Projekt A.Test 1.Case 1" is stored): it has no entries of its
        own and its subtree count is the sum below it.  The stored spelling
        wins for a path that exists as a real tag."""
        counts = self.tag_entry_counts()
        nodes = {}
        for name in sorted(counts, key=lambda n: (n.casefold(), n)):
            parts = tag_hierarchy.segments(name)
            direct = counts[name]
            for depth in range(1, len(parts) + 1):
                key = ".".join(part.casefold() for part in parts[:depth])
                real = depth == len(parts)
                node = nodes.get(key)
                if node is None:
                    node = {
                        "path": ".".join(parts[:depth]),
                        "direct": 0,
                        "subtree": 0,
                        "real": False,
                    }
                    nodes[key] = node
                node["subtree"] += direct
                if real:
                    node["direct"] += direct
                    node["real"] = True
                    node["path"] = name
        return [
            (node["path"], node["direct"], node["subtree"], node["real"])
            for _key, node in sorted(nodes.items())
        ]

    def tag_paths(self):
        """Every tag path a user can pick: stored tags plus their virtual
        ancestors, sorted case-insensitively."""
        return [path for path, _direct, _subtree, _real in self.tag_tree()]

    def entries_under(self, names):
        """Number of entries in the union of the subtrees of `names` (used
        for the merge summary so overlapping selections are not counted
        twice)."""
        ids = set()
        for name in names:
            ids.update(self._subtree_tag_ids(name))
        if not ids:
            return 0
        placeholders = ",".join("?" * len(ids))
        row = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM tag_assignments WHERE tag_id IN ({placeholders})",
            list(ids),
        ).fetchone()
        return row["n"]



    def count_tags_for_files(self, files: list[str]) -> dict[str, int]:
        """Returns a dictionary containing all tags in selected files
        and their count in selected files
        Handles up to 200 files to

        :param files: list[str]
        :return: dict[str, int]
        """
        paths = list(dict.fromkeys(map(str, files)))  # normalizacja i usunięcie duplikatów

        if len(paths) > MAX_FILES_FOR_TAG_COUNTS:
            raise ValueError(
                tr_plural("tags_db.max_files_error", MAX_FILES_FOR_TAG_COUNTS)
            )
        if not paths:
            return {}

        placeholders = ", ".join("?" for _ in paths)
        cur = self.conn.execute(
            f"""
            SELECT t.name, COUNT(distinct a.file_path) AS count
            FROM tag_assignments AS a
            JOIN tags AS t ON t.id = a.tag_id
            WHERE a.file_path IN ({placeholders})
            GROUP BY a.tag_id, t.name
            ORDER BY count DESC, t.name COLLATE NOCASE ASC
            """,
            paths,
        )
        return {row["name"]: row["count"] for row in cur}


    def retarget_file(self, old_path, new_path):
        """Repoint every tag assignment for `old_path` to `new_path` -
        called after a tagged file is moved, so its tags follow it
        instead of becoming orphaned. If `new_path` already happens to
        carry the exact same tag (whole-file or same-second timestamp),
        the two entries are merged and the higher score is kept."""
        old_path, new_path = str(old_path), str(new_path)
        if old_path == new_path:
            return
        self.conn.execute(
            "UPDATE OR IGNORE tag_assignments SET file_path = ? WHERE file_path = ?",
            (new_path, old_path),
        )
        # Any rows that couldn't move because of a conflict (new_path
        # already had that exact tag) are now redundant leftovers still
        # pointing at old_path - merge their score into the existing entry
        # (keeping the higher one) and then remove them.
        conflicts = self.conn.execute(
            "SELECT s.score AS score, t.id AS target_row_id, t.score AS target_score "
            "FROM tag_assignments s JOIN tag_assignments t "
            "  ON t.tag_id = s.tag_id AND t.file_path = ? "
            " AND t.timestamp_sec = s.timestamp_sec "
            "WHERE s.file_path = ?",
            (new_path, old_path),
        ).fetchall()
        for conflict in conflicts:
            if int(conflict["score"]) > int(conflict["target_score"]):
                self.conn.execute(
                    "UPDATE tag_assignments SET score = ? WHERE id = ?",
                    (int(conflict["score"]), conflict["target_row_id"]),
                )
        self.conn.execute("DELETE FROM tag_assignments WHERE file_path = ?", (old_path,))
        self.conn.commit()

    def remove_file(self, file_path):
        """Delete every tag assignment (whole-file and every timestamp)
        for `file_path` - used when a tagged file no longer exists on
        disk, so the stale database entries don't keep coming up."""
        self.conn.execute("DELETE FROM tag_assignments WHERE file_path = ?", (str(file_path),))
        self.conn.commit()

    # -- database management ----------------------------------------------
    def db_stats(self):
        """Return a dict with the database overview for the management
        dialog: number of assignments ("entries"), number of distinct
        files, and number of distinct tags."""
        entries = self.conn.execute("SELECT COUNT(*) AS n FROM tag_assignments").fetchone()["n"]
        files = self.conn.execute(
            "SELECT COUNT(DISTINCT file_path) AS n FROM tag_assignments"
        ).fetchone()["n"]
        tags = self.conn.execute("SELECT COUNT(*) AS n FROM tags").fetchone()["n"]
        return {"entries": entries, "files": files, "tags": tags}

    def compact(self, resolve_inaccessible=None):
        """Remove assignments whose file no longer exists on disk, then
        drop tags left without any assignments.

        ``resolve_inaccessible`` is an optional callable(path) invoked for
        every stored path that cannot be checked because access is denied
        (or the path is malformed).  It must return one of:

          * "keep"       - keep this file's entries,
          * "delete"     - delete this file's entries,
          * "delete_all" - delete this file's entries and every further
                           inaccessible file's entries without asking again,
          * "abort"      - stop compacting without deleting anything.

        Without a callback, inaccessible entries are kept.  Returns
        (removed_files, removed_entries, removed_tags, aborted)."""
        try:
            cur = self.conn.execute("SELECT DISTINCT file_path FROM tag_assignments")
            stored_paths = [r["file_path"] for r in cur.fetchall()]

            missing, inaccessible = [], []
            for path in stored_paths:
                status = _path_status(path)
                if status == "missing":
                    missing.append(path)
                elif status == "no_access":
                    inaccessible.append(path)

            delete_paths = list(missing)
            auto_delete = False
            for path in inaccessible:
                if auto_delete:
                    delete_paths.append(path)
                    continue
                if resolve_inaccessible is None:
                    continue  # no UI available - keep the entries
                decision = resolve_inaccessible(path)
                if decision == "delete_all":
                    auto_delete = True
                    delete_paths.append(path)
                elif decision == "delete":
                    delete_paths.append(path)
                elif decision == "abort":
                    return 0, 0, 0, True
                # "keep" (or anything unrecognized) -> keep the entries

            removed_entries = 0
            for file_path in delete_paths:
                removed_entries += self.conn.execute(
                    "DELETE FROM tag_assignments WHERE file_path = ?", (file_path,)
                ).rowcount
            removed_tags = self.conn.execute(
                "DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM tag_assignments)"
            ).rowcount
            self.conn.commit()
        except Exception as e:
            log_exception("compact", e)
            raise
        return len(delete_paths), removed_entries, removed_tags, False

    def tag_entry_counts(self):
        """Return ``{tag_name: number_of_entries}`` for every tag in the
        database - one query for the whole list, used by the merge/rename
        dialog to show each tag's entry count."""
        cur = self.conn.execute(
            """
            SELECT t.name AS name, COUNT(a.id) AS n
            FROM tags t
            LEFT JOIN tag_assignments a ON a.tag_id = t.id
            GROUP BY t.id
            ORDER BY t.name COLLATE NOCASE ASC
            """
        )
        return {r["name"]: r["n"] for r in cur.fetchall()}

    def tag_exists(self, name):
        """True when `name` exists as a stored tag or as a virtual ancestor
        of a stored tag (the paths offered by :meth:`tag_paths`)."""
        key = self.tag_key(name)
        if not key:
            return False
        if self._find_tag_id(name) is not None:
            return True
        pattern = (
            key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            + ".%"
        )
        row = self.conn.execute(
            "SELECT 1 FROM tags WHERE name_key LIKE ? ESCAPE '\\' LIMIT 1",
            (pattern,),
        ).fetchone()
        return row is not None

    def tag_overview(self):
        """Return list ordering metrics for every tag path.

        Covers every stored tag plus its intermediate ("virtual") ancestors.
        Each dict has:

          * ``name`` - the display path;
          * ``direct`` - entries stored directly on the real tag (0 for a
            virtual ancestor);
          * ``entries`` - all entries in the subtree - whole-file and
            timestamp entries alike, each timestamp being a separate entry;
          * ``timestamps`` - timestamp entries in the subtree;
          * ``last_assigned`` - newest ``last_assigned_at`` in the subtree;
          * ``real`` - whether a ``tags`` row exists for exactly this path.

        Used by the Tag Explorer panel for its Recent / Popular /
        Alphabetical ordering and its occurrence counts.
        """
        cur = self.conn.execute(
            """
            SELECT t.name AS name, t.last_assigned_at AS last_assigned_at,
                   COUNT(a.id) AS entries,
                   COUNT(CASE WHEN a.timestamp_sec != ? THEN 1 END) AS timestamps
            FROM tags t
            LEFT JOIN tag_assignments a ON a.tag_id = t.id
            GROUP BY t.id, t.name, t.last_assigned_at
            """,
            (WHOLE_FILE_MARKER,),
        )
        nodes = {}
        for row in cur.fetchall():
            name = row["name"]
            parts = tag_hierarchy.segments(name)
            direct = int(row["entries"])
            stamps = int(row["timestamps"])
            last = float(row["last_assigned_at"] or 0.0)
            for depth in range(1, len(parts) + 1):
                key = ".".join(part.casefold() for part in parts[:depth])
                node = nodes.get(key)
                if node is None:
                    node = {
                        "name": ".".join(parts[:depth]),
                        "direct": 0,
                        "entries": 0,
                        "timestamps": 0,
                        "last_assigned": 0.0,
                        "real": False,
                    }
                    nodes[key] = node
                node["entries"] += direct
                node["timestamps"] += stamps
                if last > node["last_assigned"]:
                    node["last_assigned"] = last
                if depth == len(parts):
                    node["real"] = True
                    node["direct"] += direct
                    node["name"] = name
        return sorted(
            nodes.values(),
            key=lambda node: (node["name"].casefold(), node["name"]),
        )

    def tag_stats(self, name):
        """Statistics for a tag path, covering its whole subtree.

        ``files`` counts distinct tagged file paths; ``timestamps`` counts
        timestamp entries (a whole-file tag does not count as one);
        ``entries`` counts every entry; ``last_assigned`` is the newest
        ``last_assigned_at`` among the tag rows in the subtree, or 0 when
        nothing was ever assigned.
        """
        ids = self._subtree_tag_ids(self.normalize_tag(name))
        if not ids:
            return {
                "files": 0, "entries": 0, "timestamps": 0,
                "last_assigned": 0.0,
            }
        placeholders = ",".join("?" * len(ids))
        row = self.conn.execute(
            f"""
            SELECT COUNT(DISTINCT a.file_path) AS files,
                   COUNT(a.id) AS entries,
                   COUNT(CASE WHEN a.timestamp_sec != ? THEN 1 END) AS timestamps
            FROM tag_assignments a
            WHERE a.tag_id IN ({placeholders})
            """,
            (WHOLE_FILE_MARKER, *ids),
        ).fetchone()
        last = self.conn.execute(
            f"SELECT MAX(last_assigned_at) AS last FROM tags "
            f"WHERE id IN ({placeholders})",
            ids,
        ).fetchone()["last"]
        return {
            "files": int(row["files"] or 0),
            "entries": int(row["entries"] or 0),
            "timestamps": int(row["timestamps"] or 0),
            "last_assigned": float(last or 0.0),
        }

    def merge_tags(self, source_tags, target_tag):
        """Merge (or rename) tags: every entry of each source tag moves to
        `target_tag` (creating the target when it does not exist yet) and the
        now-empty source tags are removed.

        Branching paths: a source may be a whole prefix. Every stored tag
        below it keeps its suffix and gets the prefix replaced by the target
        ("Projekt A.Test 1.Case 1" merged into "Projekt X" becomes
        "Projekt X.Test 1.Case 1"); an entry of the source path itself
        becomes the target. Entries are moved "as they are": a whole-file
        entry stays whole-file, a timestamp entry keeps its second, and the
        entry's score travels with it. When the target already has the same
        entry (same file; and, for a timestamp entry, the same second), the
        two merge and the **higher** score is kept. Merging a single source
        tag into another name is therefore also the "rename tag" operation.

        The target inherits the most recent "assigned"/"viewed" timestamps
        of the merged source tags, so a rename does not push the tag out
        of the "recently used" lists.

        Returns a dict with ``target``, ``sources`` (the names actually
        merged), ``entries`` (all source entries), ``moved``, ``dropped``
        and ``target_entries`` (the target's entry count afterwards), or
        None when there is nothing to do.
        """
        try:
            target = self.normalize_tag(target_tag)
            if not target:
                return None
            target_key = self.tag_key(target)
            sources = []
            for name in source_tags or []:
                name = self.normalize_tag(name)
                if not name or self.tag_key(name) == target_key:
                    continue
                if any(self.tag_key(name) == self.tag_key(existing) for existing in sources):
                    continue
                sources.append(name)
            if not sources:
                return None

            rows = self.conn.execute(
                "SELECT id, name, last_assigned_at, last_viewed_at FROM tags"
            ).fetchall()
            plan = []              # (source_id, new_name, row)
            for row in rows:
                for source in sources:
                    if not tag_hierarchy.is_under(row["name"], source):
                        continue
                    suffix = tag_hierarchy.suffix_after(row["name"], source) or []
                    new_name = target + ("." + ".".join(suffix) if suffix else "")
                    new_name = self.normalize_tag(new_name)
                    if self.tag_key(new_name) != self.tag_key(row["name"]):
                        plan.append((row["id"], new_name, row))
                    break
            if not plan:
                return None

            # Create every destination tag row first, so a row that is both a
            # source and a destination of another source is never deleted from
            # under itself.
            target_ids = {}
            for _source_id, new_name, _row in plan:
                key = self.tag_key(new_name)
                if key not in target_ids:
                    target_ids[key] = self._get_or_create_tag(new_name)
            destination_ids = set(target_ids.values())

            entries = moved = dropped = 0
            last_assigned = last_viewed = 0.0
            touched = set()
            for source_id, new_name, row in plan:
                if source_id in destination_ids:
                    continue
                target_id = target_ids[self.tag_key(new_name)]
                entries += self.conn.execute(
                    "SELECT COUNT(*) AS n FROM tag_assignments WHERE tag_id = ?",
                    (source_id,),
                ).fetchone()["n"]
                last_assigned = max(last_assigned, row["last_assigned_at"] or 0.0)
                last_viewed = max(last_viewed, row["last_viewed_at"] or 0.0)
                row_moved, row_dropped = self._merge_tag_row_into(target_id, source_id)
                moved += row_moved
                dropped += row_dropped
                self.conn.execute("DELETE FROM tags WHERE id = ?", (source_id,))
                touched.add(target_id)

            for target_id in touched:
                self.conn.execute(
                    "UPDATE tags SET last_assigned_at = MAX(last_assigned_at, ?), "
                    "last_viewed_at = MAX(last_viewed_at, ?) WHERE id = ?",
                    (last_assigned, last_viewed, target_id),
                )
            target_id = self._find_tag_id(target)
            target_entries = 0
            if target_id is not None:
                subtree = self._subtree_tag_ids(target)
                placeholders = ",".join("?" * len(subtree))
                target_entries = self.conn.execute(
                    f"SELECT COUNT(*) AS n FROM tag_assignments "
                    f"WHERE tag_id IN ({placeholders})",
                    subtree,
                ).fetchone()["n"]
            self.conn.commit()
        except Exception as e:
            log_exception("merge_tags", e)
            raise
        return {
            "target": target,
            "sources": sources,
            "entries": entries,
            "moved": moved,
            "dropped": dropped,
            "target_entries": target_entries,
        }

    def delete_tag(self, name):
        """Delete a tag and every tag below it (whole-file and timestamp
        entries alike).  Returns the number of entries that were removed,
        or 0 when nothing matches.

        Used by the "Manage All Tags" window's trash button; the caller is
        responsible for confirming with the user first."""
        try:
            ids = self._subtree_tag_ids(self.normalize_tag(name))
            if not ids:
                return 0
            placeholders = ",".join("?" * len(ids))
            removed = self.conn.execute(
                f"SELECT COUNT(*) AS n FROM tag_assignments "
                f"WHERE tag_id IN ({placeholders})",
                ids,
            ).fetchone()["n"]
            self.conn.execute(
                f"DELETE FROM tag_assignments WHERE tag_id IN ({placeholders})", ids
            )
            self.conn.execute(
                f"DELETE FROM tags WHERE id IN ({placeholders})", ids
            )
            self.conn.commit()
        except Exception as e:
            log_exception("delete_tag", e)
            raise
        return removed

    def export_csv(self, csv_path):
        """Write every assignment to `csv_path` as (tag, timestamp, path,
        score) rows - no internal ids.  A whole-file tag has an empty
        timestamp, the score is the entry's rating.  Returns the number of
        exported rows."""
        try:
            rows = self.conn.execute(
                """
                SELECT t.name AS name, a.timestamp_sec AS ts, a.file_path AS path,
                       a.score AS score
                FROM tag_assignments a JOIN tags t ON t.id = a.tag_id
                ORDER BY t.name COLLATE NOCASE ASC, a.file_path ASC, a.timestamp_sec ASC
                """
            ).fetchall()
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["tag", "timestamp", "path", "score"])
                for r in rows:
                    ts = "" if r["ts"] == WHOLE_FILE_MARKER else str(r["ts"])
                    writer.writerow([r["name"], ts, r["path"], r["score"]])
            return len(rows)
        except Exception as e:
            log_exception("export_csv", e)
            raise

    def import_csv(self, csv_path):
        """Append assignments from `csv_path`, expecting the same columns as
        :meth:`export_csv` (a header row is skipped).  The ``score`` column
        is optional - files exported before scores existed only have three
        columns and import with score 0.  Rows that duplicate an existing
        assignment - same tag, same file, and the same timestamp when one is
        given - are silently skipped instead of creating a duplicate.
        Returns (added, skipped)."""
        try:
            with open(csv_path, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            if rows and rows[0] and rows[0][0].strip().casefold() == "tag":
                rows = rows[1:]  # our own export header
            added = 0
            skipped = 0
            for row in rows:
                if len(row) < 3:
                    skipped += 1
                    continue
                tag = row[0].strip()
                file_path = row[2].strip()
                timestamp_text = row[1].strip()
                if not tag or not file_path:
                    skipped += 1
                    continue
                timestamp_sec = None
                if timestamp_text:
                    try:
                        timestamp_sec = int(timestamp_text)
                    except ValueError:
                        skipped += 1
                        continue
                score = 0
                if len(row) >= 4 and row[3].strip():
                    try:
                        score = int(row[3])
                    except ValueError:
                        skipped += 1
                        continue
                if self.assign_tag(tag, file_path, timestamp_sec, score=score):
                    added += 1
                else:
                    skipped += 1
            return added, skipped
        except Exception as e:
            log_exception("import_csv", e)
            raise

    def close(self):
        self.conn.close()
