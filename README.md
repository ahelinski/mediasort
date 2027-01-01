# MediaSort

A Python application for full-screen browsing and sorting of photos and
videos, with configurable keyboard shortcuts and a built-in dialog for
quickly copying/moving files to chosen folders.

## Installation

Requires Python 3.9+.

```bash
pip install -r requirements.txt
```

The application uses **PySide6** (Qt) together with the `QtMultimedia` module
for video playback. On Linux, video playback requires an installed multimedia
backend (usually FFmpeg is already bundled with PySide6 — check whether you
see the `Using Qt multimedia with FFmpeg` message at startup). If
audio/video do not work, install the system GStreamer/FFmpeg libraries
according to the Qt documentation for your distribution.

### Windows — in-place installation

The scripts in the repository install the application directly into the
project directory and do not require administrator privileges:

```bat
install_windows.cmd
```

To also install ffmpeg right away (required by the "Cut fragment" feature,
key `X`), run the installer with the `-WithFFmpeg` option — it will download
`ffmpeg.exe`/`ffprobe.exe` into the `tools\` directory and write their paths
into the settings:

```bat
install_windows.cmd -WithFFmpeg
```

The installer:
1. creates the `.venv` virtual environment and installs the dependencies
   from `requirements.txt` into it;
2. builds a small `MediaSort.exe` from `packaging/windows/launcher.py`
   (PyInstaller, no console), which launches the actual application from the
   venv — the Windows equivalent of the Linux `ms.desktop` file pointing to
   `.venv/bin/python3`;
3. registers `MediaSort.exe` in the **Open with** menu for images
   (`.jpg .jpeg .png .gif .bmp .webp .tif .tiff`) and videos
   (`.mp4 .avi .mkv .mov .webm .m4v .wmv .flv`) — the extension list is read
   directly from `mediasort/config.py`.

After installation, double-clicking a photo/video (or right-click → *Open
with* → MediaSort) opens the folder containing that file and jumps to it.

To make MediaSort the **default** application for a given type, choose it
once: right-click a file → *Open with* → *Choose another app* → MediaSort →
check *Always*. The installer deliberately does not overwrite default file
associations: modern Windows protects the user's choice (the `UserChoice`
mechanism), and forcing default programs from a script is ineffective or
requires user interaction.

Uninstalling (removes `MediaSort.exe`, the `.venv` and its own registry
entries; source code and application data are kept):

```bat
uninstall_windows.cmd
```

Because the installer does not overwrite other programs' default
associations, there is nothing to "restore" — the uninstaller removes only
its own entries under `HKCU\Software\Classes` (ProgID `MediaSort.Media`,
`OpenWithProgids` entries and `Applications\MediaSort.exe`). If MediaSort
was previously chosen as the default program, Windows will offer a program
choice the next time such a file is opened. Additional uninstaller options:
`-Force` (no questions) and `-DeleteData` (also remove `settings.json`,
`tags.db`, logs).

Updating the code after a `git pull` does not require reinstallation (the
exe runs the code directly from the repo). `MediaSort.exe` is rebuilt
automatically only when `packaging/windows/launcher.py` changes; force a
package update with
`.venv\Scripts\python.exe -m pip install --upgrade -r requirements.txt`.

## Running

Open a whole folder (starts at the first file alphabetically):

```bash
python main.py /path/to/folder/with/photos
```

Open a **specific file** — the application loads the folder it resides in
and immediately jumps to that file (the `←`/`→` arrows still switch to
other files in the same folder):

```bash
python main.py /path/to/folder/photo.jpg
```

If nothing is given, the current directory is used:

```bash
python main.py
```

A custom settings file:

```bash
python main.py /path/to/folder --settings /path/to/my_settings.json
```

By default, settings are kept in `mediasort/settings.json` (the file is
created automatically at first launch if it does not exist).

## Features

### Navigation
- `→` — next file in the folder (while viewing photos); while viewing a
  video it instead seeks by 15 s (see the Video section) — the video context
  takes priority for this key.
- `←` — analogously, previous file for photos / seek backward for videos.
- `PgDown` / `PgUp` — always go to the next/previous file in the folder,
  **regardless of whether a photo or a video is currently displayed** — this
  guarantees you can always move from a video to a photo and back, even when
  `→`/`←` are busy seeking. Navigation wraps around at the ends of the
  list.
- `F1` — opens the **keyboard-shortcut reference** (see
  [Configuring keyboard shortcuts](#configuring-keyboard-shortcuts)):
  all effective bindings, quick tags, fixed dialog keys and the path of
  the settings file currently in use.

### File information (small on-screen text)
- Top-left corner: `{file name} ({number}/{total number of files})`, always
  visible, updated on every file change.
- Top-right corner, videos only: `{current time mm:ss} / {total time mm:ss}`,
  updated live during playback. If the file is also selected (see below),
  the time label moves down so it does not overlap the `[x]` marker.

### Selecting multiple files
- `/` — selects or deselects the current file. The selection persists until
  the application is closed or the browsed file set changes (e.g. through
  the Browse panel) — the selection from a previous set is not carried over.
- When the current file is selected, an `[x]` marker appears in the
  top-right corner of the screen.
- The copy/move dialog has an additional panel on the right side:
  - **Operation context**: "Selected (N)" or "Current file" — decides
    whether `Enter`/`Alt+C`/`Alt+M` apply to all selected files or only to
    the currently displayed one. With files selected, "Selected (N)" is the
    default; with nothing selected, "Current file" is the default and the
    "Selected (0)" option is disabled. The radios stay in sync when "Invert
    selection"/"Select all" changes the selection, so the chosen context
    always matches the operation actually performed.
  - **Invert selection (i)** — selects all unselected files in the folder
    and deselects those selected so far.
  - **Select all (a)** — selects all files in the folder.
  - **Selection summary** — three sections, "Selected", "Remaining" and
    "Folder" (preview of the folder currently chosen in the destination
    list), with small file previews: if a group contains 3 files or fewer,
    each one is previewed; otherwise the first and last file are shown with
    a count of the files in between. Videos show a generic play icon
    (no frame decoding).
- **Filter (`F`)** — toggles a mode that shows only selected files:
  - If the current file is not selected when the filter is enabled, the
    application immediately jumps to the next selected file.
  - While the filter is on, `→`/`←` jump only between selected files
    (wrapping at the ends).
  - The label in the top-left corner then takes the form
    `{file name} (x/y -selected)`, where `x` is the current file's position
    among the selected ones and `y` is the total number of selected files.
  - Pressing `F` again disables the filter and restores normal
    navigation/label.
  - If nothing is selected, `F` does nothing (there is nothing to filter).
    The filter turns itself off if the selection drops to zero while it is
    active (e.g. after deselecting the last file or after moving all
    selected files).

### Photos
- Full-screen display on a black background.
- A photo is scaled to fill the screen while keeping its aspect ratio, but
  is never enlarged by more than the `image_max_zoom` setting (default
  `4.0` = 400% of its native size). Small photos are therefore shown
  centered with black bars around them instead of being stretched across
  the whole screen, which would look blurry (e.g. a 500 px wide photo on a
  3840 px screen is displayed at most 2000 px wide). Photos **larger** than
  the screen are still shrunk to fit it. Set `image_max_zoom` to a very
  large value (e.g. `1000.0`) to restore the old "always fill the screen"
  behaviour.
- `Esc` — closes the application.
- `→` — next photo/file in the folder.
- `←` — previous photo/file in the folder.
- Photo orientation is read from the EXIF `Orientation` tag (just like in
  other viewers), so photos taken with a rotated camera display in the
  correct, upright orientation.
- The photo's **whole-file tags** are shown in the top-right corner (see
  "Tag overlay" under Videos) - each with its score and the same `−` / `+`
  buttons.

### Videos
- Full-screen playback.
- `→` — seek 15 s forward (configurable interval).
- `←` — seek 15 s backward.
- `Space` or the **left mouse button** (clicking outside the progress bar) —
  pauses or resumes playback.
- `E` — jumps to the **next timestamp tag** in the current file relative to
  the current frame; `Q` — to the **previous** one. It takes into account
  ALL timestamp tags in that file, regardless of their name (and when
  browsing by a specific tag — also timestamps of other tags, not only the
  browsed one; when the Browse panel's "Jump to matching timestamp tags"
  option is active — only the selected tags' timestamps). Navigation wraps
  at the ends of the tag list. Works only while watching a video.
- **Skipping tagged fragments (`skip_tags`)** — the `skip_tags` list in
  `settings.json` (e.g. `["skip"]`) names timestamp tags that mark a
  fragment to jump over. As soon as playback reaches such a tag, the player
  jumps to the **next timestamp tag of the file** (whatever its name) or to
  the **end of the video** when there is no later tag. Example: with tags
  `skip@0:01`, `tag1@0:05`, `skip@0:10`, the first second plays, then the
  player jumps to 0:05, plays up to 0:10 and the video ends there.
  Consecutive skip tags are merged into a single jump, a tag at the same
  second as a skip tag does not end the fragment, and the whole-file tags
  are ignored. The list is empty by default (the feature is off); the
  camelCase spelling `skipTags` also works.
- Progress bar:
  - normally takes up 0.5% of the screen height,
  - when the cursor is in the bottom quarter of the screen, the bar grows to
    10% of the screen height and becomes semi-transparent (50% opacity),
  - holding `Ctrl` "zooms" the bar — at the moment the key is pressed the
    range freezes at a slice of the video length (25% by default,
    configurable via the `video_zoom_ratio` setting in settings.json),
    anchored on the **mouse cursor**: the slice's start slides
    proportionally with the cursor's horizontal position (cursor at the
    left edge -> the very start of the video, at the right edge -> the
    very end), so the time under the cursor stays exactly under it inside
    the zoomed slice. The range does not move further while `Ctrl` is
    held, even if the video keeps playing,
  - **clicking (or dragging with the left mouse button held) on the bar
    seeks the video to the corresponding position** — in normal mode relative
    to the whole video length, and in zoom mode (`Ctrl`) relative to the
    currently displayed, frozen range.
  - The bar can also show **cutting marks** (see below).

### Cutting a video fragment (without transcoding)

- `[` — sets the **start** (A) of the fragment to cut at the current
  position; `]` — the **end** (B). The marks are drawn on the progress bar
  (green and orange tick, highlighted A–B range) and shown in the time label
  in the top-right corner (`[A 0:10,7 · B 0:15,0]`). Changing the file
  clears the marks.
- `X` — opens the **"Cut fragment"** dialog (the video is paused then). The
  dialog lets you adjust the A/B times (format `m:ss` or `m:ss.t`, e.g.
  `1:30.5`), choose the cut mode and the destination folder, and the name of
  the new file (the source is never overwritten; name collisions are
  resolved by appending ` (1)`, ` (2)`, …). The window opens immediately —
  it does not scan keyframes before the user confirms the choice.
- After clicking **"Cut"** a progress bar appears right away, and all the
  work (keyframe analysis for the exact/clean mode and the FFmpeg cut
  itself) runs in the background on a separate thread — the window does not
  freeze even with very large files. The bar is "working" during analysis
  and shows a percentage during the cut; the exact result range (after
  snapping to a keyframe) appears as soon as the analysis finishes. The
  operation can be cancelled. A file saved to the currently browsed folder
  is immediately visible in navigation.
- **Timestamp tags follow the fragment**: tags assigned to seconds of the
  source that fall inside the cut fragment are automatically copied to the
  new file with the time shifted by the fragment start — e.g. a tag `@0:12`
  in a fragment cut from 0:10,7 becomes the `@0:01` tag of the new file
  (the actual, possibly keyframe-snapped, start is taken into account). A
  tag satisfying `start ≤ tag time < end` of the fragment is copied; a mark
  exactly at the fragment end and tags assigned to the whole file (not to a
  second) are not copied. Duplicates are skipped and the source is left
  untouched.

Cutting is based on FFmpeg in **stream copy** mode (`-c copy`), i.e. a
remux of packets — the video is **not transcoded**, so the operation is
lossless and takes a fraction of a second per amount of material. The
`ffmpeg` and `ffprobe` tools are required (PySide6 ships only the FFmpeg
libraries for QtMultimedia, without a CLI). The application looks for them
in this order: `ffmpeg_path`/`ffprobe_path` from `settings.json` → PATH →
binaries in `tools/` next to the code. On Windows the simplest way is to
run the installer with `-WithFFmpeg`:

```bat
install_windows.cmd -WithFFmpeg
```

Cut modes in the dialog:
- **Fast (lossless remux)** — default. `ffmpeg -ss A -to B -c copy`: modern
  players (including MediaSort) start playback exactly at A; the file may
  physically contain a few hidden frames ("pre-roll") from the previous
  keyframe, invisible during playback.
- **Exact (boundary re-encode)** — only the few-second segment between A and
  the next keyframe is transcoded (with the source's parameters), the rest is
  copied losslessly and then joined. The fragment starts exactly at the
  requested frame and the file is "clean". Available for H.264/HEVC.
- **Clean file (keyframe)** — an option of the fast mode: the start is
  snapped to the nearest keyframe (before or after the mark), so the file
  begins at a real keyframe and plays everywhere, but the mark may shift by
  a fraction of a second. Keyframe analysis happens only after the cut is
  confirmed (in the background), and the actual result range is shown in the
  window as soon as the analysis finishes — opening the dialog and editing
  times never requires scanning the file.

Detailed technical description and tests: `docs/plan-wycinanie-wideo.md`.

### File operation dialog (copy / move)

This dialog serves only to copy and move files — browsing files is handled by
the non-modal Browse panel (`B`), described below. Folder selection uses the
same tabbed selector as the Browse panel (Relative / Favourites / History
tabs, folder list and always-editable path field).

- `C` — opens the dialog with the default action **Copy**.
- `M` — opens the dialog with the default action **Move**.
- **In Relative mode**: `Enter` **navigates** to the selected position in
  the list (enters a subfolder or goes up via `...`) instead of running the
  action — so you can freely descend and come back. To still run the
  default action (copy/move) in Relative mode, use `Ctrl+Enter`.
- **In History/Favourites modes** (where there is no subfolder navigation):
  `Enter` normally runs the default action, as before.
- `Ctrl+Enter` — **Force Apply**: always runs the default action (copy/move),
  regardless of the mode or which control has focus. This is the same
  `confirm_action` binding used by the Browse panel's Apply.
- `Alt+C` — forces **copying**, regardless of the default action the dialog
  was opened with.
- `Alt+M` — forces **moving**, analogously.
- After **copying** the dialog closes and the application stays on the same
  file.
- After **moving** the dialog closes and the next file from the list is
  loaded automatically.
- With nothing selected, the dialog automatically selects the **Current
  file** context and the operation applies to the current file.
- With focus in the folder list, `↑`/`↓` navigate the list, `←`/`→` switch
  between the Relative / Favourites / History tabs without wrapping, and the
  configured `R`/`H`/`F` bindings jump directly to those modes. The tabs can
  also be clicked; the first entry is selected by default.
- Below the tabs and list there is an always-editable path field that
  mirrors the selected entry of the list. Clicking it or pressing `F2`
  focuses the field and selects its text, so you can type your own path
  freely:
  - `Enter` confirms the change and immediately runs the dialog's default
    action (copy or move) with the typed value, regardless of the list
    selection,
  - `Esc` cancels the dialog.
  - After clicking Copy/Move the system tries to use exactly that value as
    the destination — if the folder does not exist, it offers to create it;
    if the path is invalid (e.g. points to an existing file instead of a
    folder), it shows an error and does not close the window.
- Folder modes:
  - **Relative (R)** — lists folders around the current file's folder. The
    `...` entry goes one level up (hidden when at the filesystem root);
    selecting a subfolder and pressing `Enter` enters it (arbitrarily deep)
    and `Backspace` goes one level up.
  - **Favourites (F)** — a list of folders added manually by the user. The
    most recently used location is selected by default (if it is on the
    favourites list).
  - **History (H)** — up to 20 most recently used locations (newest first).
    If the history is empty, the current file's folder is selected by
    default.
- `Ctrl+D` (or the "Favourites +/-" button) — adds/removes the currently
  selected location from favourites (available in Relative and History
  modes; in Favourites mode it only allows removing an entry).
- The application remembers the most recently used list mode and restores it
  by default the next time the dialog opens (first launch = Relative mode).

### Move to trash (`Delete`)
- `Delete` asks what should go to the system **trash** (recycle bin):
  - **nothing selected** — the question is about the current file, with the
    answers "Yes" / "No";
  - **something selected** — the dialog says how many files are selected and
    offers four answers: **"Selected files"**, **"Unselected files"** (the
    files outside the selection, i.e. inside the list being browsed - handy
    for "keep what I marked, drop the rest"), **"Current file"** and
    **"Cancel"**.
- The main answer is the default one: Return accepts "Yes" (no selection)
  or "Selected files" (with a selection) right away, while `Esc` - or
  clicking "No"/"Cancel" - cancels without touching anything.
- The files are moved to the operating system trash, so they stay
  restorable from the desktop:
  - **Windows** — the Recycle Bin (`SHFileOperationW` with `FOF_ALLOWUNDO`),
  - **Linux/BSD** — the freedesktop.org trash (`~/.local/share/Trash` with
    its `files/` + `info/` folders and a `.trashinfo` per item, or the
    per-mount trash folder for files on another device); GLib's `gio trash`
    is used when it is available,
  - **macOS** — `~/.Trash`.
  No extra Python package is needed for any of them.
- Trashed files disappear from the list being browsed, the selection is
  cleaned up and the next file is shown. If some of the files cannot be
  moved (e.g. they were already gone), the rest is still trashed and a
  warning lists the failures.
- The tags of trashed files stay in the database (restoring a file from the
  trash therefore keeps its tags); entries pointing at files that are gone
  can be cleaned up with the "inaccessible files" check in `F10`.

### Browse panel (`B`)

The non-modal Browse panel at the left edge has four accordion sections
and an **Apply** / **Hide** footer.
Nothing is scanned until **Apply** (Force Apply, `Ctrl+Enter` by default),
which builds the new file list and hides the panel; **Hide**, `B` or the
cancel key closes it.

1. **Folder** — **Current** (the folder currently open), **Any** (all files
   known to the tag database, without a disk scan) or **Browse** (choose a
   folder with the same folder selector component as the Copy/Move dialog:
   Relative/Favourites/History tabs, folder list and path field with the same
   navigation keys). **Include subfolders** extends Current and Browse down
   to `browse_subfolder_depth` levels (default 1; ignored for Any).
2. **Tag** — type an existing tag path (suggestions appear after two
   characters) and add it with `Enter` or a suggestion; selected tags have
   `×` buttons and there is a **Clear all** action. A parent tag matches its
   whole subtree; **OR** matches files carrying any selected tag and **AND**
   requires all of them. Unknown text stays in the field.
3. **Filter** — **Skip Images** / **Skip Videos** (mutually exclusive), **Skip
   tags with score below** and **Skip not selected** (available with
   Current/Any and a non-empty selection). The score threshold also dims
   low-scored tags over the video and skips them in `E`/`Q` navigation.
4. **Sort By** — **File name**, **File size** (largest first) or **Tag score**
   (requires selected tags and falls back to File name). **Jump to matching
   timestamp tags** (requires tags, on by default when first available): a
   video starts at the first matching timestamp of any selected tag and
   `E`/`Q` navigate only those selected tags.

The folder mode produces the base list; selected tags restrict it, and
filters/sorting are applied on top. With **Any** and no tags, the result is
every file known to the tag database.

### Tag Explorer panel (`E`)

The non-modal Tag Explorer panel sits at the left edge, in the same place as
the Browse panel: opening one hides the other. It is the planned replacement
for the Manage All Tags window (`F9`, still available for now) and, like the
other side panels, does not pause the video.

- The **Recent / Popular / Alphabetical** buttons above the list choose the
  order. Plain `Left`/`Right` switch between them without wrapping while the
  tag list (or a mode button) has focus; in the Filter field they move the
  text cursor. **Recent** puts the most recently added tags first,
  **Popular** the tags with the most occurrences (every timestamp entry
  counts separately, even within one file) and **Alphabetical** sorts
  case-insensitively. Tags are branching paths: the list also shows virtual
  parent paths, and a parent's count covers its whole subtree.
- The **Filter** field only narrows the list (case-insensitive substring); it
  never selects or adds a tag. It uses the shared tag selector in input-only
  mode, so its suggestions merely fill the text; `Enter` moves focus to the
  list, and `E`/`B` are typed normally in the field.
- Every row shows the tag name, its occurrence count, a pencil (**edit**) and
  a magnifier (**show the next occurrence**). The magnifier orders files by
  their highest score for the tag, from highest to lowest (filename/path
  breaks ties), starts at the top-scored file and keeps the panel open.
  Within one file the whole-file entry comes first, then timestamps
  ascending; consecutive clicks and the `→`/`←` arrows keep walking this
  sequence and wrap around.
- The bottom **Tag preview filters** — **Skip Images**, **Skip Videos**
  (mutually exclusive) and **Skip tags with score below** with a number —
  choose only which files/entries the magnifier and its tag-browse sequence
  walk. **Only Tag** and **Only Timestamp** (also mutually exclusive)
  further restrict the preview to whole-file entries or timestamp entries.
  They never change the tag list or its occurrence counts. Files are always
  ordered by their highest score, and a changed filter or tag starts again
  at the top-scored file.
- The pencil opens an edit dialog with the tag's statistics: number of
  tagged files, number of timestamp entries, and when it was added last. The
  name field (the tag selector in input-only mode) accepts a new name, which
  renames the tag and all its occurrences; picking an existing tag asks
  whether to merge the two. Whole-file and timestamp entries keep their
  timestamps and scores, and coinciding entries keep the higher score.
  Renaming or deleting a parent path applies to its whole subtree. A small
  trash button deletes the tag after confirming the number of occurrences;
  **Save** and **Cancel** close the dialog.
- **Hide**, `E` or the cancel key closes the panel unless a text field has
  focus.

### Tag library

Tags and file references are stored in a local SQLite database
(`mediasort/tags.db`, created automatically). A tag is a short string (up
to 24 characters, longer ones are truncated; spaces inside are allowed).
The same tag cannot be assigned twice to the same file, nor twice to the
same second of a video — such an attempt is silently ignored (without an
error message).

**Branching tags.** A tag name may be a hierarchy of levels separated by
dots: `root.sub.sub`. A lookup for a path covers that tag itself **and
every tag below it** — looking up `Projekt A` finds `Projekt A`,
`Projekt A.Test 1`, `Projekt A.Test 1.Case 1`, ...; a bare lower-level name
(`Test 1`) is not a path on its own and returns nothing (the lookup is
always anchored at the root). Levels are matched case-insensitively and a
tag's identity ignores letter case: `PROJEKT A` and `Projekt A` are the
same tag, the first spelling is reused, and a database migrated with
several case variants of one tag merges them into the **lowercase**
spelling (entries merge, the higher score wins). Intermediate levels that
are not stored as tags themselves (e.g. `Projekt A.Test 1` when only
`Projekt A.Test 1.Case 1` exists) still appear as selectable "virtual"
nodes in the tag lists, with a count equal to the sum of the entries below
them.

**Tags and the file lifecycle:**
- When a tagged file is **moved** (copy/move dialog, Move action), all of
  its tag-database entries **follow it** to the new location automatically —
  no need to re-tag anything. If the destination file happened to already
  have the same tag, the duplicate is silently skipped (without an error).
- If while browsing by tag (`Alt+T`) the system comes across a file that
  **no longer exists** on disk (e.g. it was deleted outside the
  application), it automatically removes all of its entries from the tag
  database and **silently moves to the next file** — without an error
  dialog.

- **`Ctrl+T` — assign tag** — opens a dialog with the list of **most
  recently assigned tags** (newest on top); tags already assigned to the
  current file are marked with `✓`. You can choose a tag from the list or
  type a new one. Typing in the field also autocompletes, **level by
  level**: after two characters of a root the popup lists the root tags
  starting with those letters, and after a dot it lists the next level of
  the chosen path (only the next segment is shown - picking it fills the
  full path, so a further dot continues down the hierarchy). The first
  `↓` fills the field with the first suggestion, further `↓`/`↑` walk
  through the rest. The same per-level suggestions appear in `T` and in
  the merge/rename target field of `F9`, and in the `Alt+T` field. The dialog
  keeps the full feature set of the file
  operation dialog — the "Selected/Current file" context, "Invert
  selection"/"Select all" and the "Selected"/"Remaining" previews. The
  third preview panel, "Tag", shows the first and last file carrying the
  currently typed/selected tag plus the total number of its occurrences.
  `Enter` (or the button) assigns the tag to the selected files or to the
  current file (depending on the context) — files already tagged with it are
  skipped without an error.
- **`T` — File Info Panel** — opens a non-modal panel at the right edge of
  the screen, on top of the main window and covering the tag overlay. The
  video keeps playing; the panel itself does not pause it. It has two
  sections and a **Hide** button at the bottom:
  - **File** — the current file's `Name:`, `Size:`, `Folder:`, `Created at:`
    and `Updated at:` lines, one under another. Below them:
    - **Move** / **Copy** — open the usual Move / Copy dialog limited to the
      current file;
    - **Delete** — asks whether to move the current file to the trash.
    The three dialogs pause the video while they are open (the same
    behaviour as the M / C / Delete shortcuts), and the panel follows the
    new current file after a move or deletion.
  - **Tags** — a tag field with the same per-level autocomplete as the
    assign dialog (suggestions after two typed characters, walked with
    `↓`/`↑`); it accepts existing tags and new names. Below it are the ten
    most recently assigned tags, newest first; clicking one fills the field.
    - `Enter` / **Tag** — assigns the typed tag to the whole file;
    - `Shift+Enter` / **Timestamp** — assigns it at the current playback
      second (the button is disabled for photos).
    Below the buttons is the list of the current file's tags (whole-file
    tags first; timestamp tags shown as `{TAG} | {score} | {MM:SS}`) with
    these per-row actions:
    - **`−` / `+`** — lower/raise the score of that entry by one; a score
      defaults to 0 and is shown after the name once it is nonzero, e.g.
      `Tag | 2 | 00:30`;
    - **magnifier** — (timestamp tags only) jumps to that moment;
    - **pencil** — opens the tag editor: name, time with `−1s`/`+1s`
      buttons, pending score `−`/`+`, a magnifier for timestamp tags, and a
      trash that removes the entry immediately;
    - **trash** — removes exactly that entry from the file.
    The row(s) of the tag at the current playback position are highlighted;
    the highlight follows the playback.
  - **Hide** closes the panel; `Esc` and `T` (outside the tag field) do the
    same. `T` reopens it.
- **`Alt+T` — browse by tag** — opens a dialog with the list of **recently
  browsed tags** (separate from the Browse panel — this one shows each
  OCCURRENCE of the tag separately, including timestamp marks in videos):
  you choose a tag (from the list or by typing), see its preview (first and
  last file + number of occurrences), and after confirming the application
  shows the first file with that tag. From then on `→`/`←` move between
  successive **occurrences** of the tag — a file tagged at the whole-file
  level, or a specific video second (this even works while watching a video,
  where `→`/`←` normally seek by 15 s). If the same tag is assigned both to
  a whole video and to second 5:11 of that same file, browsing that tag
  first shows the file from the beginning, and the next "Next" jumps to 5:11
  in the same file (without reloading the file — just a seek). The file
  label then shows the format `{file name} (x/y -tag:{tag name})`.
  - Navigation is **aware of the current frame**, not just a counter: if the
    user also seeks/plays the video so that the current position lands
    *between* two timestamp marks of the same tag (e.g. watching a file with
    tags at 1:01 and 3:00 while the player is at 2:00), `Next`/`Previous`
    correctly choose the nearest next/previous mark relative to the actual
    position, rather than rigidly following the list order.

### Manage All Tags (`F9`)

The earlier standalone tag-management window; the Tag Explorer panel (`E`)
above is its planned replacement. It opens with `F9` (pressing `F9`
again brings it to the front; `Esc` or the "Close" button closes it) and can
stay open while you browse, so the magnifier and the arrow keys can walk
through the tags. Every tag is listed with its number of entries, and each
row offers:

- **the magnifier** — shows the next occurrence of the tag without closing
  the window. It walks through every file carrying the tag and every
  timestamp in it, with files sorted by their highest score for the tag
  (highest first; filename/path breaks ties). The first click starts at the
  top-scored file; within one file a whole-file entry comes first, followed
  by timestamps in ascending order, and after the last occurrence the tour
  wraps around to the start. The application switches to tag-browse mode, so
  `→`/`←` keep walking the same sequence afterwards.
- **the trash** — deletes the tag and **all** of its entries from the
  database, after a confirmation. If that tag was being browsed or was
  shown in the timestamp overlay, the display is refreshed.
- **clicking the tag name** — adds it to the *source tags* selection of the
  merge/rename action below (the `×` on the right-hand list removes it).
- **the filter field** — shows only the tags whose path **starts** with the
  typed text (case-insensitive prefix match: `Te` lists `Test`, `test 1`,
  `tetete`, ...).
- **Merge / Rename** — the chosen source tags are listed on the right (each
  with its number of entries and an `×`), the target tag is typed in (an
  existing tag via autocomplete, or a brand-new name), and after a
  confirmation — worded as a *rename* for one source tag and as a *merge*
  for several — every entry of the source tags is moved to the target tag
  and the source tags are deleted. A source may also be a **branch**: its
  sub-tags keep their suffix and get the prefix replaced
  (`Projekt A.Test 1` → `Projekt X.Test 1`); deleting a tag removes its
  whole subtree (the confirmation shows the total):
  - whole-file tags become whole-file tags of the target;
  - timestamp tags keep their timestamp (the video second);
  - every entry **keeps its score** - a rename or merge never resets the
    ratings;
  - when the target already has the exact same entry (the same file, and
    for a timestamp tag the same second), the two merge and the **higher**
    score is kept;
  - with a single source tag this is exactly a **rename**.
- **Play / Pause** starts or stops the video shown behind the window
  (disabled while a photo is displayed). Opening the window pauses a playing
  video; when you used the Play/Pause button the playback state is left
  exactly as you set it, otherwise the state from opening is restored on
  close. The Play/Pause state is remembered across file changes: a paused
  video is followed by a paused one, a playing video by a playing one, and
  showing a photo does not touch the state at all (the next video still
  plays when it was playing before).

### Database management (`F10`)

The database window shows the number of entries, files and tags, and offers
five maintenance operations:

- **Compact database** — removes entries whose file no longer exists on
  disk (and tags left without any entries). Paths that cannot be checked
  (no access) are shown one by one: you can keep them, delete them, delete
  all remaining inaccessible ones, or abort.
- **Export to CSV** — writes every entry as a `tag,timestamp,path,score` row
  (a whole-file tag has an empty timestamp).
- **Import from CSV** — reads the same format and appends the rows,
  skipping those duplicating an existing entry. Files exported before
  scores existed (three columns) import fine — their entries get score 0.
- **Export folder…** — pick a folder and every tag entry of the files inside
  it (and all its subfolders) is written to `mediasort-export.json` **in that
  folder**, with paths **relative** to it (always with `/`), so the whole
  folder can be moved anywhere without losing the tags. The JSON holds the
  tag name, the timestamp (or `null` for a whole-file tag) and the score of
  every entry. Files outside the chosen folder are not exported.
- **Import folder…** — pick the folder again after moving it: the export
  file is found inside it (the canonical `mediasort-export.json`, or another
  `*.json` carrying the MediaSort marker) and every entry is recreated for
  the files' **new** absolute paths. Relative paths are joined onto the
  chosen folder; both separators are accepted (`sub/clip.mp4` and
  `sub\clip.mp4`), and absolute paths from another system (e.g.
  `C:\Users\…\MyFolder\sub\clip.mp4`) are mapped by keeping what follows
  the exported root folder name. Paths trying to leave the chosen folder
  (`..`) are ignored.
  - Import is idempotent: entries that already exist are skipped (their
    score is kept), so importing twice is harmless.
  - Files listed in the export but absent from the folder are skipped and
    reported (they do not create dead entries in the database).
  - A typical cross-system move: **Export folder** → move/rename the folder
    in the OS → **Import folder** in the new place (on any machine/OS and in
    any database).

## Configuring keyboard shortcuts

Every action can have **one or more** triggers (key and/or mouse button) —
just provide a list in `settings.json`. The old format (a single string
instead of a list) still works, for convenience and backward compatibility.

Press **`F1`** (the `show_shortcuts` action in `navigation_keys`, default
`F1`) at any time to open a scrollable reference of the current bindings.
It lists the effective values from the settings file, the defaults used for
actions that are absent from the file, the quick tags, and the keyboard
shortcuts fixed in the dialog code, together with the full path of the
settings file currently in use. The **Source** column tells whether a row
comes from the file, from the application defaults, or is built into the
code. The path is a **clickable link**: clicking it opens the settings file
in the system's default editor/associated application (Windows file
association; on Linux `xdg-open` via Qt's `QDesktopServices`). Changes made
in the opened file take effect after the application is restarted. The
reference also opens from inside dialogs; `Esc` or `Enter` closes it.

Keys are written in the Qt format, e.g. `"Right"`, `"Escape"`, `"Space"`,
`"C"`, `"Alt+C"`, `"Ctrl+D"`. Mouse buttons are written as `"MouseLeft"`,
`"MouseRight"`, `"MouseMiddle"`, `"MouseBack"`, `"MouseForward"`
(optionally with a modifier, e.g. `"Ctrl+MouseLeft"`). Assigning a mouse
button works for all configurable actions in the sections below. Mouse and
wheel bindings act only while the pointer is over the main media window —
clicking or scrolling in the Browse panel, Tag Explorer panel, dialogs and
pop-up menus never pauses playback or navigates files. The video progress
bar keeps left-button handling so that clicking it always seeks the
material.

### Three sections, one priority rule

- **`navigation_keys`** — general shortcuts active whenever browsing
  (regardless of whether a photo or a video is displayed).
- **`video_keys`** — shortcuts active **only** while watching a video.
- **`file_dialog`** — shortcuts active **only** while a dialog owns the
  keyboard, or while the folder list in the Browse panel has focus: copy/move
  and the Browse panel share `R`/`H`/`F`, `F2` and `Esc`; the assign-tag
  dialog uses its `I`/`A` keys (invert/select all).

**Priority rule**: if the same physical button is set in both
`navigation_keys` and a context section (`video_keys`), the contextual
action wins **while that context is active**. In the default configuration
`→`/`←` are assigned to both `navigation_keys.next`/`prev` and
`video_keys.seek_forward`/`seek_backward` — so while viewing a photo `→`
goes to the next file, and while viewing a video `→` seeks by 15 s. The
`PgDown`/`PgUp` keys are set **only** in `navigation_keys`, so they always
act as "next/previous file", **regardless of whether a photo or a video is
currently displayed** — this guarantees you can always move from a video to
a photo and back, even when the arrows are busy seeking.

```json
{
  "navigation_keys": {
    "quit": ["Escape"],
    "next": ["Right", "PgDown"],
    "prev": ["Left", "PgUp"],
    "next_section": ["Ctrl+Tab"],
    "previous_section": ["Ctrl+Shift+Tab"],
    "show_copy_dialog": ["C"],
    "show_move_dialog": ["M"],
    "show_browse_panel": ["B"],
    "show_tag_explorer_panel": ["E"],
    "toggle_select": ["/"],
    "trash_file": ["Delete"],
    "toggle_filter": ["F"],
    "show_tag_selected_dialog": ["Ctrl+T"],
    "show_manage_tags_dialog": ["T"],
    "show_manage_all_tags_dialog": ["F9"],
    "show_browse_tag_dialog": ["Alt+T"],
    "show_db_management_dialog": ["F10"],
    "show_shortcuts": ["F1"]
  },
  "video_keys": {
    "seek_forward": ["Right"],
    "seek_backward": ["Left"],
    "seek_seconds": 15,
    "toggle_pause": ["Space", "MouseLeft"],
    "next_timestamp_tag": ["E"],
    "prev_timestamp_tag": ["Q"],
    "set_cut_start": ["["],
    "set_cut_end": ["]"],
    "show_cut_dialog": ["X"]
  },
  "file_dialog": {
    "copy": ["Alt+C"],
    "move": ["Alt+M"],
    "confirm_action": ["Ctrl+Return"],
    "mode_relative": ["R"],
    "mode_history": ["H"],
    "mode_favourites": ["F"],
    "toggle_favourite": ["Ctrl+D"],
    "edit_location": ["F2"],
    "cancel": ["Escape"],
    "invert_selection": ["I"],
    "select_all": ["A"]
  }
}
```

Note: the "browse by tag" mode (`Alt+T`) has even higher priority than the
video context — while it is active, `→`/`←` always move between tag
occurrences, even while watching a video (see the Tag library section
above).

The non-modal **Browse panel** (`show_browse_panel`, default `B`) is a
separate tool window at the left edge of the screen. While it has focus it
owns the keyboard: its text fields accept normal typing (so pressing `B`
there types a letter instead of hiding the panel), its folder list uses the
`file_dialog` bindings for folder modes (`R`/`H`/`F` by default), favourites
(`Ctrl+D`), path editing (`F2`) and cancel (`Esc`); the main-window
shortcuts above are not triggered until focus returns to the main window.
The generic actions `next_section` / `previous_section` (defaults
`Ctrl+Tab` / `Ctrl+Shift+Tab`) cycle through the panel's sections while the
panel has focus; the new section gets its usual initial focus. With focus in
the main window those actions are inert and the normal `next`/`prev`
bindings apply — so the same physical key can move between files in the main
window and between sections in the panel.
Clicking **Browse** moves focus to the folder list at once. With that list
focused, `Left`/`Right` step through the Relative/Favourites/History tabs
(without wrapping) while `Up`/`Down` select folders, `Enter` descends and
`Backspace` goes up in Relative mode. `B` — or the configured cancel key
(`Esc` by default) — hides the panel. Opening a section puts focus on its
main control: Folder on the selected Current/Any/Browse button, Tag on the
tag field, Filter on its first checkbox and Sort By on its first radio
button (focused without changing the selected sort option). With Tag
active, the edit-location binding (`F2` by default)
returns to the tag field and selects its text; it uses the same
`file_dialog.edit_location` setting, without a separate shortcut entry.

In the **Tag** section, typing offers the existing tag paths (including
parent paths). `Enter` or a suggestion adds the tag, clears the field and
keeps the focus there; duplicates are ignored and an unknown entry stays in
the field. Selected tags can be removed one by one or with "Clear all tags".
**OR** matches files carrying any selected tag; **AND** requires all of them.
A selected parent tag matches its whole subtree.

The **Tag Explorer panel** (`show_tag_explorer_panel`, default `E`) shares
the left edge with the Browse panel: opening one hides the other. While it
has focus it owns the keyboard; `Left`/`Right` switch its Recent / Popular /
Alphabetical modes while the list (or a mode button) has focus, its Filter
field accepts normal typing, and `E` hides it unless a text field has focus.
`B` from the Tag Explorer switches back to Browse.

**Force Apply** (`Ctrl+Enter`, the shared `file_dialog.confirm_action`
binding) applies the panel settings from any focused control, including the
tag and path fields and their suggestion popup. The same action runs the
default copy/move operation in the Copy/Move dialog.

The **Filter** section has mutually exclusive **Skip Images** / **Skip
Videos** switches, **Skip tags with score below** (input default `0`) and
**Skip not selected**. The score option is enabled only while at least one
tag is selected: each selected tag counts for a file only when it has an
occurrence at or above the threshold, and the OR/AND rule then applies. The
same threshold also dims/skips low-scored tags over the video. **Skip not
selected** is available only with Folder Current/Any and at least one
selected file; toggling the selection in the main window updates its state
live. The collapsed title lists the active filters; options that lose their
precondition are disabled and cleared.

**Sort By** offers File name, File size (largest first) and Tag score
(highest selected-tag score first; available only with tags and falling back
to File name when the tags disappear). **Jump to matching timestamp tags**
is enabled with tags and defaults to on when it becomes available: a video
starts at the first matching timestamp of any selected tag (a timestamp wins
over a whole-file entry of the same tag), and `E`/`Q` navigate only those
selected tags, still honoring the score threshold when it is active. File
navigation is unchanged and the OR/AND choice continues to affect only file
selection.

Example: to make quitting work under both `Esc` and `Q`, just set
`"quit": ["Escape", "Q"]`.

### Quick tags and quick timestamps (auto-tags)

Quick tags are **user-defined — none are configured by default** (no tag
name is imposed). Add a key-to-tag mapping under `"quick_tags"` in
`settings.json`, for example:

```json
"quick_tags": {
  "1": "My tag",
  "F2": "Another tag"
}
```

Pressing the key assigns the tag on its right to the current file. The F1
shortcut reference lists exactly the entries from your settings file
(Source: File) and shows an example of this notation when the list is empty.
A quick-tag key is checked after the other shortcuts, so if a key is already
used by an earlier action, that action takes precedence.

Earlier versions wrote `Rating 1` … `Rating 5` into `quick_tags` by default.
Those entries are no longer added automatically. If they already exist in
your settings file, they are ordinary user entries — remove them if unwanted.

Quick timestamp tags use the same idea for a video's current playback second.
Add a separate mapping under `"quick_timestamps"` in `settings.json`
(`"quickTimestamps"` is accepted as an alias), for example:

```json
"quick_timestamps": {
  "2": "Highlight",
  "F3": "Marker"
}
```

While a video is shown, pressing the key assigns the tag on its right at the
current second; on a photo the key does nothing. The F1 shortcut reference
lists these entries separately and shows the same "none configured" hint when
the mapping is empty. Keys are checked after the other shortcuts, and on a
video a quick-timestamp binding takes precedence over a quick-tag binding
using the same key.

You can also change the list of extensions treated as photos/videos
(`image_extensions`, `video_extensions`), the history limit
(`history_max_size`) and the subfolder search depth in the Browse panel
(`browse_subfolder_depth`, default 1). How much a small photo may
be enlarged to fill the screen is controlled by `image_max_zoom` (default
`4.0` = 400%, see the Photos section above), and `skip_tags` (e.g.
`["skip"]`) lists the timestamp tags whose fragments are jumped over
during playback (see the Videos section).

Video cutting settings: `ffmpeg_path` / `ffprobe_path` (explicit paths to
the binaries; `null` = search in PATH and in `tools/`), `cut_default_mode`
(`"fast"` or `"exact"` — the mode preselected in the dialog) and
`cut_clean_file` (whether the "clean file" option is enabled by default).

## UI language

The UI language is set with the `language` key in `settings.json` and can
be changed to any language that has a file in `mediasort/translations/`
(e.g. `"language": "en"` for English or `"language": "pl"` for Polish).
English is the default.

## Project structure

```
MediaSort/
├── main.py                     # application entry point
├── requirements.txt
├── README.md
└── mediasort/
    ├── config.py                # settings, history, favourites
    ├── key_utils.py              # keyboard shortcut matching
    ├── file_scanner.py            # scanning folders for media
    ├── image_viewer.py            # photo display widget
    ├── video_viewer.py            # video widget + progress bar
    ├── video_cutter.py            # cutting a video fragment (ffmpeg -c copy, 3 modes)
    ├── cut_dialog.py              # "Cut fragment" dialog (X key)
    ├── thumbnails.py               # thumbnail generation (previews)
    ├── selection_preview.py        # selection summary widget
    ├── folder_list.py              # low-level Relative/History/Favourites list logic
    ├── folder_selector.py          # shared folder selector (tabs, list, path, shortcuts)
    ├── file_operation_dialog.py   # copy/move dialog + selection
    ├── tags_db.py                  # local tag database (SQLite)
    ├── tag_hierarchy.py            # branching tags: paths, subtree lookups, per-level suggestions
    ├── tag_assign_dialog.py        # tag assignment dialog (Ctrl+T)
    ├── tag_suggestions.py          # tag autocomplete popup for the tagging dialogs
    ├── tag_selector.py             # reusable tag input/selector (Browse multi-select; File Info / Tag Explorer input-only)
    ├── file_info_panel.py          # File Info Panel (T): file metadata, tags, file actions
    ├── tag_editor.py               # shared tag entry editor (name, score, timestamp)
    ├── tag_browse_dialog.py        # browsing files by tag (Alt+T)
    ├── db_management_dialog.py     # database tools: compact, CSV, folder export/import (F10)
    ├── browse_query.py             # folder/DB queries, tag filtering and sorting
    ├── browse_panel.py             # non-modal Browse panel (B): accordion + sections
    ├── tag_explorer_panel.py       # non-modal Tag Explorer panel (E): modes, filter, edit/delete, magnifier
    ├── tag_edit_dialog.py          # edit tag dialog: statistics, rename/merge, delete
    ├── shortcuts_dialog.py         # keyboard-shortcut reference window (F1)
    ├── folder_export.py            # export/import a whole folder's tag data (relative paths)
    ├── manage_tags_dialog.py       # Manage All Tags (F9): browse/delete/merge + Play-Pause
    ├── trash_dialog.py             # "move to trash" confirmation (Delete key)
    ├── trash.py                    # system trash: Recycle Bin (Windows) / freedesktop (Linux)
    ├── icons.py                    # small vector icons drawn with QPainter
    ├── i18n.py                     # UI translations (tr / tr_plural)
    ├── translations/               # translation files (en.json, pl.json)
    ├── main_window.py             # main application window
    ├── settings.json              # settings file (auto-created)
    └── tags.db                     # tag database (auto-created)
```
