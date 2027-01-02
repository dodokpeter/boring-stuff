# Changelog

All notable changes to this project are documented here, in the spirit of
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

**Convention:** a command being renamed or removed is always a **Breaking**
change and gets its own line under that heading - not folded into
"Changed". `background` replacing `set-wallpaper` (below) is the case this
convention exists for: it silently broke the live taskbar Jump List for
anyone who'd already run `setup_taskbar_icon.py`, and nothing said so
anywhere until it broke. When you see a Breaking entry, re-run
`boring-setup taskbar` (and `boring-setup explorer-menu`) if the changed
command was one of the ones registered there.

This file starts tracking from here - earlier history lives in `git log`,
not backfilled here.

## [Unreleased]

### Breaking
- `email-extract <file.msg>` ("Extract email" in the Explorer menu) creates
  the PDFs next to the `.msg`, named `<.msg name>_<attachment name>.pdf`, and
  no longer moves the `.msg` into the drop folder or saves to
  `~/.boring-stuff/output`. It uses attachments only - `.pdf` links in the
  e-mail are not downloaded. `email-extract` without an argument still
  processes the drop folder as before (issue #188).
- `batch` runs only `yt`, `summarizator` and `noop` from the queue, not
  every boring-stuff command: a queued `move-to -s <local folder>` moved
  local files into the shared cloud folder, and a queued
  `batch-schedule --run` started copies of itself without end. Other lines
  are logged as not run. `batch` and `batch-schedule --run` also refuse to
  start inside a queued run.
- `vocab.folder` is replaced by one folder per language,
  `vocab.<code>.folder` (e.g. `vocab.de.folder`), and the file is now named
  `YYYY-MM-DD_words_from_pc.md`; a second run the same day adds to it. A
  `vocab.folder` left in `BoringStuff.yml` is ignored - set the language's
  folder in Boring admin instead (issue #145).
- `hello` removed: it was a demo command. Check an installation with `stats`
  instead. The top-level `scripts/` package is gone with it. See issue #108.
- `lucky` removed - use a browser search or bookmarks instead (issue #108).
  The `googlesearch-python` dependency is gone with it.
- `openwebs` removed - use browser bookmark folders ("Open all") instead
  (issue #108). The `openwebs` setting and its editor in Boring admin are
  gone; an `openwebs:` section left in `BoringStuff.yml` shows under Other.
- `mapit` removed (issue #108).
- `pinterest` removed (issue #108). The `pinterest.randomBoard` setting and
  the `xmltodict` dependency are gone; a `pinterest:` section left in
  `BoringStuff.yml` shows under Other in Boring admin.
- `shared-drive` removed - `move-to -s` creates the share folder when it
  moves something there (issue #108).
- None of these were in the taskbar Jump List or the Explorer menu, so no
  setup needs re-running. After upgrading, run `uv sync`, which also
  removes their `.exe` files.
- The taskbar Jump List and the Explorer menu start `.bat` launchers that
  setup now writes to `~\.boring-stuff\wrappers` - the ones in
  `cases/devs/taskbar/` and `cases/devs/explorer_menu/` are gone. **After
  upgrading, re-run `boring-setup taskbar` and
  `boring-setup explorer-menu`**, or their items stop working (a pinned
  Boring icon is updated by the re-run). See issue #115.
- `batch` runs only boring-stuff commands from `toProcess.txt`, without a
  shell: any other line (`git pull`, `python x.py`, pipes, redirects, `&`)
  is no longer run - it is logged as a failure with the reason, and the
  queue goes on. Whoever could write to the cloud folder could otherwise
  run anything on this PC. `batch --dry-run` shows which lines would be
  refused. See issue #107.
- `set-wallpaper` renamed to `background`.
- `youtube` renamed to `yt` (module file `cases/webs/youtube.py` renamed to
  `cases/webs/yt.py` to match). `youtube` no longer runs.

### Security
- `qrd` prints control characters and bidi controls in a code's text as
  escapes (`\r`, `\x1b`, `\u202e`) with a note, so a code can't make the
  console show a harmless link while another one is copied. The clipboard
  text stays exactly as decoded.
- `batch`: a queued `summarizator` reads only files inside the cloud folder,
  and a queued `yt` uses no browser cookies (`--browser` is refused there).
- Other programs are no longer started by their bare name, which Windows
  looks up in the current folder first - often the folder of a downloaded
  file, where a planted `ffmpeg.exe` would have run. The new
  `core/programs.py` searches only the absolute `PATH` folders, skips the
  current folder and accepts only `.exe` files: `git` (`prune-branches`),
  `ffmpeg`/`ffprobe` (`joinfiles`, `mp4to3`, `splitfiles`, `shrink`, and
  yt-dlp in `yt` through `ffmpeg_location`), `claude` (`summarizator`,
  `translate`) and calibre's `ebook-convert` (`epubconvert`). `schtasks`
  and the launchers' `ping` are started from `%SystemRoot%\System32`.
  **Re-run `boring-setup taskbar` and `boring-setup explorer-menu`** so the
  launchers in `~\.boring-stuff\wrappers` get the full `ping` path.
- Dependencies with known vulnerabilities upgraded (issue #135):
  `pillow` 12.3.0 -> 13.0.0 (among others a heap buffer overflow in the
  JPEG decoder - `shrink`, `negative`, `clipsave` and `background` open
  pictures), `certifi` -> 2026.11.20, `urllib3` -> 2.8.0, `yt-dlp` ->
  2026.12.12, `soupsieve` -> 4.1.5. **After upgrading, run `uv sync`.**
- `pillow` 13.0.0 -> 13.1.0, a security release (`shrink`, `negative`,
  `daterename`, `qrd` and `email-extract` open pictures). **After upgrading,
  run `uv sync`.**

### Added
- Addons (issue #190): commands from other git repositories, public or
  private, in a git clone of Boring Stuff. `boring-addon add <repo address>`
  clones one into `addons/` (ignored by Git) and installs it; `update`,
  `list`, `remove` and `sync` manage them. An addon can bring settings, a
  section in Boring admin and `boring-setup` targets; its commands can be
  switched off and have a hotkey, but never run from the `batch` queue.
  `setup.ps1` installs the addons again after `uv sync`, and
  `new-computer.ps1` has `-Addons`. See `examples/hello-addon`.
- `email-extract <folder>` creates PDFs from the attachments of every `.msg`
  in a folder, and `daterename --sent <file|folder>` prefixes `.msg` files
  with the date the e-mail was sent. Both are in the Explorer menu on folders
  and `.msg` files - re-run `boring-setup explorer-menu` (issue #188).

- `qrd` (issue #179): reads the QR code in an image in the clipboard (a
  screenshot, a copied picture or image file) and copies its text; several
  codes are read top to bottom, one per line. A link is never opened.
  "Read QR code from clipboard (qrd)" in the taskbar Jump List after the
  `qr` entry (re-run `boring-setup taskbar` to get it). Adds the
  `zxing-cpp` library (prebuilt wheels, no compiler needed).
- `qr` (issue #178): turns the clipboard text into a QR code and puts the
  QR image back in the clipboard, ready to paste into Outlook, Word or
  Teams. Also "QR code from text" in Text actions, with the QR shown in the
  preview, and "QR code from clipboard (qr)" in the taskbar Jump List after
  Encode base64 (re-run `boring-setup taskbar` to get it). Adds the `segno`
  library (pure Python).
- `leadsSK` national notices and award report (issue #169): calls for
  tenders from the Vestník verejného obstarávania (ÚVO's open data on
  data.slovensko.sk) join the SK draft - below-threshold ones TED
  doesn't have; a notice also on TED is shown once. A weekly draft
  "Summary awards for SK YYYY-MM-DD" lists the top winners of Slovak IT
  contracts (TED and Vestník results) with two CSVs, as for AT. New
  settings `leadsSK.sources` and `leadsSK.awardsDay`; `leadsSK --awards`.
- `leadsESA` (issue #170): open ESA tenders and calls for proposals from
  esa-star Publication (no login) as their own Outlook draft "Summary
  leads for ESA YYYY-MM-DD" with a CSV - open to AT/SK (configurable),
  closing date ahead, keywords in title or description. Own settings
  `leadsESA.*`, state, log and daily task (`boring-setup leadsESA`); the
  AI cost cap is shared with leadsAT and leadsSK.
- `leadsSK` (issue #168): new Slovak IT tenders from TED (Bratislava
  marked) as their own Outlook draft "Summary leads for SK YYYY-MM-DD"
  with a CSV - leadsAT's code with the country as a parameter. Own
  settings `leadsSK.*`, state, log and daily task (`boring-setup
  leadsSK`); the AI cost cap is shared with leadsAT.
- `leadsAT` v2 (issue #165): Austrian national notices from the
  Kerndatenquellen on data.gv.at (eForms XML) join the daily draft, marked
  `AT-national` and shown once when also on TED; a weekly second draft
  `Summary awards for AT YYYY-MM-DD` with the top winners of the last 12
  months and two CSVs; an AI go/no-go (Go / Maybe / No-go with a reason)
  from public tender documents against a skills matrix kept outside the
  repo; and a monthly AI cost cap. New settings `leadsAT.sources`,
  `leadsAT.goNoGoScore`, `leadsAT.skillsFile`, `leadsAT.aiMonthlyCapUsd`,
  `leadsAT.awardsDay`; new option `--awards`. `--no-summary` now turns
  every Claude call off. The daily draft lists the keywords it was scored
  with.
- `leadsAT` (issue #163): new public IT tenders in Austria (focus: Vienna)
  from TED's Search API, as an Outlook draft "Summary leads for AT
  YYYY-MM-DD" with a CSV attached - never sent. Scored by keywords, sorted
  by score then deadline, never the same tender twice. A Summary column -
  one sentence, the roles and the technologies - is written by Claude from
  each tender's TED description (TED's own text when Claude can't). Query,
  CPV codes, keywords, recipients, lookback, model and time are `leadsAT.*`
  settings.
  `boring-setup leadsAT` registers the daily task `BoringStuffLeadsAT`.
- `vocab-digest`: `me.vocab-summary-email.<code>` sends one language's email
  to another address, or none with `off` - only its file is saved
  (issue #145).
- `epubconvert`: convert an EPUB book to PDF (A4) and Markdown (text
  only) with calibre's `ebook-convert`, next to the book. It is also in the
  Explorer menu on `.epub` files; re-run `boring-setup explorer-menu`.
  See issue #143.
- Vocabulary levels: each word translate adds carries its CEFR level
  (A1-C2, Claude's estimate), shown on the card and in the email. A new
  setting `vocab.levels` keeps your level per language (B1 by default),
  editable in Boring admin. vocab-digest puts the words at your level and
  one above first, and translate picks a sentence's unknown words for your
  level. `vocab-digest --fill-levels` gives the words saved before a level.
  See issue #140.
- `translate` and `vocab-digest`: a word added from a highlighted sentence
  shows both the sentence (the word in bold in the email) and Claude's
  example, each with its translation - before, the window showed only the
  example and the email only the sentence. See issue #136.
- `shrink`: a smaller copy of a photo or a video for sharing, next to the
  original (`photo.jpg` -> `photo_small.jpg`). Pictures (jpg, png, webp,
  heic) are scaled to `shrink.max_side` and saved at `shrink.jpeg_quality`;
  videos (mp4, mov) go through ffmpeg at 1280 px, H.264 and AAC. Also in the
  Explorer menu as "Shrink for sharing" - re-run
  `boring-setup explorer-menu` to get it. New dependency: `pillow-heif`.
  See issue #76.
- `translate`: a **Language** picker in the window. When Claude detects the
  wrong language, pick the right one and the text is translated again in it;
  the word is then added under that language. The languages are configurable
  as `vocab.languages` (default English, German, Italian) - also in Boring
  admin -> Vocabulary - and `vocab-digest` sends its emails in that order.
  See issue #132.
- The taskbar Jump List ends with last week's 3 most-used commands, refreshed
  every Monday by a scheduled task that `boring-setup taskbar` registers,
  after a busy week only (more than 3 commands and more than 50 runs). **Re-run
  `boring-setup taskbar`** to get it; `--uninstall` removes the task too
  (issue #53).
- `setup\new-computer.ps1` and `setup/winget-packages.json`: set up a new
  computer from a git clone in one re-runnable script - programs
  (`winget import`), `setup.ps1`, settings (`config-backup --restore`) and
  the Windows integration, with `-DryRun`. See INSTALL.md (issue #110).
- `translate` - translate a highlighted English, German or Italian word or
  sentence into Slovak with Claude (base form, article, meanings, example),
  in a window by the mouse pointer; Enter adds the word to today's words,
  B opens an online dictionary. `vocab-digest` emails the words through
  Outlook, one email per language, to `me.vocab-summary-email` (nothing
  when there are no new words); `boring-setup vocab` schedules it each
  morning. See issue #125.
- Boring admin lists keys it doesn't know under **Other** also when they
  share a section with known ones (e.g. `me.name` beside
  `me.vocab-summary-email`).
- **Text actions** in the taskbar Jump List, right after Boring admin
  (re-run `boring-setup taskbar`). See issue #123.
- `text-actions` - a window that runs a text command (decode/encode
  base64, pretty-print/minify JSON) on the clipboard's text, with a
  preview; best started from a global hotkey. The text commands are
  registered in `core/text_actions.py`. See issue #121.
- A command's hotkey is shown next to its name in the Explorer menu, the
  taskbar Jump List and Boring admin's Commands section;
  `boring-setup hotkeys` refreshes the menu and the Jump List. See issue
  #112.
- `boring-setup hotkeys` warns about a hotkey that Windows or another
  program already uses (it tries to register each one with Windows first).
  See issue #118.
- Global hotkeys for commands, through AutoHotkey v2: set them under
  `hotkeys` in `BoringStuff.yml` (e.g. `clipsave: "^!s"`) or in Boring
  admin, then run `boring-setup hotkeys`. It writes
  `~\.boring-stuff\boring-stuff.ahk` and starts it at logon;
  `--uninstall` removes it. See issue #109.
- `uv tool install git+https://github.com/dodokpeter/boring-stuff` is now
  a supported install, next to the git clone (which stays the way to
  develop). New `boring-setup taskbar|explorer-menu [--uninstall]` sets up
  the Windows integration from either install. The `summarizator` agent
  definition moved into the package (`cases/devs/summarizator_agent.md`)
  and is passed to `claude` directly, so it no longer needs the repo as its
  working directory. See issue #115.
- `INSTALL.md`: how to install on a new PC, put the commands on `PATH`,
  add the optional Windows integration, move settings from another computer,
  upgrade and uninstall. The git clone stays the one supported install -
  `uv tool install` was evaluated and doesn't fit (issue #111).
- `config-backup`: backs up `BoringStuff.yml` and `usage.jsonl` to
  `<cloud.folder>/config-backup/<computer>/` (the newest 5 timestamped
  copies plus a latest copy), lists the backups (`--list`) and restores one
  (`--restore [--from <computer>]`, saving the local files as `.bak` and
  asking first). See issue #77.
- `summarizator` summarizes e-books (`.epub`): title, author and chapters
  read with the standard library; a long book is summarized chapter by
  chapter, then combined, and the saved summary lists every chapter's
  summary. A book summary makes many calls (one per chapter).
  DRM-protected books are refused. Also in the Explorer menu - re-run
  `setup_explorer_menu.py`. See issue #82.
- Commands can be switched off on this device (e.g. for a company policy):
  `policy.disabled` in `BoringStuff.yml`, edited with switches in **Boring
  admin -> Commands**. A switched-off command prints `<command>: not allowed
  to run on this device` and exits 1. Everything stays allowed by default.
  See issue #103.
- **Boring admin** in the taskbar Jump List (first item); `boring-admin` is
  now a windowed app (`[project.gui-scripts]`) that starts with no console,
  and a second start brings the open window to the front. Run `uv sync`,
  then re-run `cases/devs/taskbar/setup_taskbar_icon.py` to refresh the Jump
  List. See issue #99.
- `boring-admin` - a window (customtkinter) for editing
  `BoringStuff.yml`: one section per command built from the settings
  registry, a control per type, defaults and reset, checks as you type,
  notes kept as YAML comments, unknown keys editable under Other, a `.bak`
  of the previous file and a warning when another program changed it. New
  dependency `customtkinter` - run `uv sync`. See issue #98.
- `json-pretty` repairs well-known JSON mistakes before formatting - Jira/
  Confluence markup, Markdown code fences, trailing commas, comments, single
  and smart quotes, unquoted keys, Python literals, text before/after the
  JSON - and lists every repair under `REPAIRED:`. `--strict` turns this
  off. See issue #95.
- `json-pretty` explains invalid JSON: an upper-case `ERROR:` line (easy to
  spot in the console), the line and column with a `^` marker, and a likely
  cause for common mistakes (Jira/Confluence markup, single quotes, trailing
  commas, comments, unquoted keys, Python literals, extra text). See issue
  #93.
- `summarizator` summarizes several files into one combined summary:
  `summarizator <file> <file> ...` skips (and lists) unsupported, missing and
  text-less files, summarizes each file, then combines them into
  `summary_yyyy_mm_dd___HH_mm_ss.md` (analyzed files, common summary and next
  actions, a short summary per file). `maxParts` counts the parts of all
  files. In the File Explorer, selecting several files and choosing
  "Summarize" makes one combined summary (one window stays open), and a new
  "Send to -> Boring - Summarize" shortcut handles any selection - re-run
  `setup_explorer_menu.py`. With several files, paths with spaces must be
  quoted. See issue #85.
- `summarizator` reads more file types: subtitles (`.srt`, `.vtt`), logs
  (`.log`), data files (`.csv`, `.json`, `.xml`, `.yaml`, `.yml`),
  spreadsheets (`.xlsx`), OpenDocument text (`.odt`) and presentations
  (`.pptx`, new dependency `python-pptx` - run `uv sync`). The agent is told
  the file kind and the whole file's size. Large files split between lines,
  rows, cues or slides; CSV/`.xlsx` parts repeat the header row (and sheet
  name). "Summarize" appears on these types in the File Explorer menu too -
  re-run `setup_explorer_menu.py`. See issue #81.
- `summarizator` summarizes the parts of a long document up to 4 at a time
  instead of one after another (a 247-page book: ~4 min -> ~2 min), and shows
  clearer progress: reading, document size, each part's time, total time.
  See issue #87.
- `summarizator <file>` summarizes a text document (`.txt`, `.md`, `.pdf`,
  `.docx`, `.msg`, `.eml`, `.html`, `.htm`, `.rtf`) and suggests next
  actions via the new `summarizator` Claude Code agent
  (`.claude/agents/summarizator.md`), called through the installed `claude`
  CLI in headless mode with no tools. Prints the result and saves it as
  `<name> - summary.md`; long documents are split and combined
  automatically, capped by `summarizator.maxParts`. Output language via
  `summarizator.language`. New dependencies `python-docx` and `striprtf` -
  run `uv sync`. Also "Summarize (summarizator)" in the File Explorer menu
  on those types - re-run `setup_explorer_menu.py`. See issue #80.
- PDF support in `splitfiles` and `joinfiles` (via the new `pypdf`
  dependency - run `uv sync`). `splitfiles <file.pdf>` splits by page count
  (`-p N`, otherwise prompted, default configurable via
  `splitfiles.pdf_pages_per_part`, 10), folding a remainder under 1/6 of a
  part into the last one, into the same `<name> - parts\` folder as video.
  `joinfiles <folder>` now joins either `.m4a` or `.pdf` files
  (`joined.pdf`), and refuses a folder that mixes both. In the File
  Explorer menu: "Split into parts" on `.pdf` files, and new "Join files
  (joinfiles)" on folders - re-run `setup_explorer_menu.py` to pick them
  up. See issue #74.
- `daterename <file|folder>` prefixes files with their date and keeps the
  original name (`IMG_4821.jpg` -> `2026-09-26_14-05-33_IMG_4821.jpg`).
  The date is the modification time by default, the creation time with
  `--created`, or the EXIF capture date with `--exif` (falling back to the
  modification time, reported in the summary). On a folder it renames the
  files directly in it. Already-dated files are skipped, nothing is
  overwritten, and `--dry-run` previews. Also in the File Explorer
  right-click menu as "Rename with date" (files and folders) and "Rename
  with photo date (EXIF)" (folders and photo types) - re-run
  `setup_explorer_menu.py` to pick them up. See issue #75.
- `makezip [folder]` zips a folder (default: the current directory) and
  everything in it into `<parent>\<name>_yyyy_mm_dd___HH_mm_ss.zip`, beside
  the folder, with the folder as the archive's top-level entry. The folder
  is never modified and an existing zip is never overwritten. Also
  available as "Make a zip version" in the File Explorer right-click menu,
  on folders only - re-run `setup_explorer_menu.py` to pick it up. See
  issue #71.
- `splitfiles <file.mp4>` splits a large file into ~30-minute parts (`-m N`
  for a different length, otherwise prompted, default configurable via
  `splitfiles.minutes`), via ffmpeg's segment muxer with stream copy (no
  re-encoding). A remainder under 5 minutes is folded into the previous
  part instead of becoming its own tiny file; a file that would end up as
  a single part is reported as "nothing to split". Parts go into a
  sibling `<name> - parts\` folder - the original file is never modified.
  Only `.mp4` is supported for now. Counterpart of `joinfiles` - also
  available from the File Explorer right-click menu on `.mp4` files. See
  issue #67.
- `joinfiles <folder>` joins every `.m4a` file already sitting in a folder
  into one (`<folder>/joined.m4a`), in alphabetical filename order, via
  ffmpeg's concat demuxer with stream copy (no re-encoding). Needs at
  least 2 files; a `joined.m4a` from a previous run is excluded from the
  input set before joining. Only `.m4a` is supported for now. Prints each
  file's name in the order it was joined. See issue #64.
- `batch` runs a queued list of commands from `<cloud.folder>/toProcess.txt`
  sequentially, removing each line from the queue as it completes
  (atomically, so an interrupted run leaves the remaining work intact) and
  logging successes/failures/failure-diagnostics per day under
  `<cloud.folder>/logs/`. `batch --dry-run` lists what would run without
  touching anything. New `noop` command (`noop`/`noop --fail`) exists to
  exercise `batch` against a real subprocess in tests. See issue #60.
- `batch-schedule` registers an opt-in daily Windows Scheduled Task that
  runs `batch` at a configured time (`batch.scheduleTime`, 24-hour
  `HH:MM:SS` with seconds always `00` - Windows Task Scheduler has no
  finer precision - default `03:00:00`) - nothing is scheduled until it's
  run explicitly; `uv sync`/
  `setup.ps1` never register a task on their own. `--status` shows the
  task's current trigger vs. the configured time; `--uninstall` removes
  it. Runs quietly via `pythonw.exe` (no console window), "only when
  logged on" (no Windows password stored), and skips (not catches up) a
  day the machine is off/asleep for. See issue #62.
- Every command now records its own usage (command name + timestamp) to
  `~/.boring-stuff/usage.jsonl` - purely local, last 10 calendar weeks
  kept, older entries pruned automatically. New `stats` command prints a
  report: overall usage and a per-calendar-week (Monday-Sunday) breakdown.
  See issue #52; the taskbar Jump List auto-refreshing itself from this
  data is tracked separately in #53, not part of this change.
- `email-extract` processes `.msg` email files dropped into a configured
  folder: saves PDF attachments, saves image attachments and combines them
  into a PDF, and downloads any `.pdf` link found in the body - all into
  an output folder, named `<yyyy-mm-dd> <sender name>`, with a content-hash
  check so a repeated email/link doesn't produce duplicate output. See
  issue #50 for the ruled-out trigger mechanisms (Jump List item, taskbar
  icon, shortcut icon all refuse the drop - a real Explorer folder window
  is the only one that works). Also available from the taskbar Jump List.
- `shared-drive` ensures a "share" folder exists inside the configured
  cloud folder (e.g. a Google Drive for Desktop mount), creating it if
  missing - no API or OAuth needed since the sync client already mounts it
  as a real directory. Uses the shared `cloud.folder`/`cloud.share` config
  (see `move-to`, below) - no separate config of its own.
- `move-to -s`/`move-to -o` moves a file or folder to the configured cloud
  share/output folder (`<cloud.folder>/<cloud.share>` or
  `<cloud.folder>/<cloud.output>`) - plain `shutil.move`, no Drive
  API/OAuth. Also available from the new File Explorer right-click menu
  (files and folders) - see below. See issue #58.
- A "Boring" File Explorer right-click submenu
  (`cases/devs/explorer_menu/setup_explorer_menu.py`, registered under
  `HKCU` so no admin elevation is needed): `move-to` (share/output) on
  every file and folder, plus `negative`/`mp4to3`/`email-extract` on
  their relevant file types only. Hidden under "Show more options" on
  Windows 11 by default (a platform limitation, not a bug). See issue #58.
- `negative` and `mp4to3` now also accept a single file (not just a
  folder) - `negative <picture>` inverts just that one picture,
  `mp4to3 <file.mp4>` extracts just that one file's audio - so the new
  Explorer right-click menu can act on a single clicked file.
- `email-extract <file.msg>` (a new optional argument) moves that file
  into the drop folder before processing it - what the Explorer
  right-click menu uses; still defaults to processing whatever's already
  in the drop folder when no argument is given.
- `background <color>` sets a solid desktop color (a standard 12-color
  palette, falling back to CSS3/X11 color names) instead of a random
  picture.
- `yt` (see Breaking, above) now gives every download its own subfolder
  under `~/.boring-stuff/output` (the same folder `email-extract` writes
  into, replacing the old hardcoded `~/Videos/YoutubeDownload`), named
  after the video/playlist title - a well-defined `<content-folder>` so
  the new `-c` flag has something self-contained to move. `-a`'s mp3 now
  lands in `<content-folder>/audio/` instead of alongside the video.
  `-t<langcode>` downloads a transcript into `<content-folder>` and is
  repeatable (e.g. `-ten -tsk` for English + Slovak); a language that
  isn't available is reported without aborting the rest of the download.
  `-c` moves the content folder to `<cloud.folder>/<cloud.output>` after
  a successful download - the same shared cloud config `move-to` uses
  (plain local path, e.g. a Google Drive for Desktop mount - no
  API/OAuth). See issue #55.
- `json-pretty` (and `json-pretty --minify`) pretty-prints or minifies the
  clipboard's JSON text in place.
- Scripts with a required config value (`background`'s wallpaper directory,
  `pinterest`'s board URL) now prompt for it and save the answer instead of
  crashing with `KeyError` when it's missing.
- Taskbar Jump List items show the command they run as a hover tooltip.
- `cases/devs/taskbar/setup_taskbar_icon.py --uninstall` removes the
  registered Jump List, shortcut, and icon (see the "Uninstalling" section
  in `README.md`).
- CI now runs a `lint` job (`ruff`) and tests on both `ubuntu-latest` and
  `windows-latest`, so the Windows-only code actually gets exercised.

### Changed
- `email-extract` asks before it downloads the `.pdf` links of an e-mail from
  the drop folder (Enter means no; nothing is downloaded without a console).
  Set `outlook.pdfLinks` to `on` to download without asking, as before, or to
  `off`. At most 10 links and 120 seconds per e-mail; skipped links are listed.
- `email-extract` ignores PDF links longer than about 2000 characters.
- `email-extract` and the leads commands also check the address they connected
  to when they download from a link, before sending anything.
- The config file (`~/.boring-stuff/BoringStuff.yml`) keeps its comments,
  key order and blank lines when a command saves a value - it's now read and
  written with `ruamel.yaml` (replaces PyYAML - run `uv sync`), atomically.
  All config keys, with their defaults and checks, are listed in one
  registry, `core/configuration/settings.py`. See issue #97.
- `email-extract` prints full folder paths: the drop, output and processed
  folders at the start, where a given `.msg` was moved from and to, where
  each processed `.msg` ended up, and the output folder at the end (#90).

### Fixed
- Media file names and folders (issue #153):
  - `mp4to3` extracts audio from `.MP4` and mixed-case extensions in both
    modes, changes only the final extension and rejects non-MP4 files.
  - `splitfiles` can split MP4s with a `%` in the file or folder name.
  - `yt` no longer adds quotes around video and playlist titles with spaces.
    `yt -c` gives repeated downloads separate folders such as `My Video (1)`.
  - `move-to` and `yt -c` put the number after the whole name of a folder:
    `Dr. Who (1)`, not `Dr (1). Who`.
- `email-extract` (issue #152): a long subject no longer blocks the queue
  (the processed name is truncated, and a failed move is reported while
  the rest still runs); a `.pdf` link in the body is downloaded only from
  a public address (redirects checked too), with a size cap and an
  overall deadline, and only saved when it really is a PDF.
- `batch` keeps commands added to `toProcess.txt` during a run for the next
  run, along with comments and blank lines. Scheduled runs no longer open
  a console window for each command or `schtasks` call (issue #147).
- `setup.ps1` runs `uv sync` in the clone even when started elsewhere.
  If it fails, setup stops before writing settings or the PowerShell
  profile. After moving the clone, run setup again to update the
  `boring` shortcut. A profile that isn't saved as UTF-8 is left alone,
  with a warning (issue #155).
- `negative` follows the camera's EXIF orientation so portrait photos stay
  upright. A damaged image or a file that cannot be saved is reported and
  skipped without stopping the rest of the folder (issue #151).
- The Boring menu in the File Explorer no longer disappears when more than 15
  files are selected - re-run `boring-setup explorer-menu` (issue #188).
- `email-extract` puts transparent images on a white background in the combined
  PDF (they could turn black) and turns phone photos the right way up.
- `email-extract` recognizes a combined image PDF it has already created
  instead of adding `(1)`, `(2)`, ... on every run (part of issue #152).
- Fixes from a repo review (issue #154):
  - `clipsave` no longer zips a folder into itself when the copied folder
    holds Downloads (your home folder, say): the archive is left out, so
    it no longer grows until the disk is full. Files it can't read (in
    use, such as NTUSER.DAT) are left out and listed; if the archive
    can't be written, the partial one is deleted.
  - `background` picks only picture files (never `desktop.ini`,
    `Thumbs.db` or a subfolder), changes nothing when the folder has no
    pictures, and exits 1 when Windows refuses the wallpaper.
  - `daterename` no longer adds a second date to a dated file when
    `daterename.format` has a date of varying length (`%d %B %Y`:
    "05 May 2026" vs "26 September 2026").
- Core fixes from a repo review (issue #148):
  - The `.bat` launchers of the taskbar Jump List and the Explorer menu are
    written in UTF-8 and switch their window to UTF-8 (`chcp 65001`), so
    `boring-setup taskbar` / `explorer-menu` no longer crash when the
    install path has letters like č or Ľ (a profile like `Ľubomír`).
  - `usage.jsonl` is no longer rewritten by every command: a command adds
    its line, and old entries are pruned only when there are some. A lock
    file (`usage.jsonl.lock`) lets commands started at once (many photos
    sent to a Boring item) take turns, so no entry is lost.
  - A settings section whose keys are all commented out (for example
    `cloud:`) no longer crashes move-to, yt -c, batch, config-backup and
    others: they ask for the value, as for a missing section.
- `leadsAT` and `leadsSK` no longer stop when the national notice cache
  can't be saved (issue #174), for example on a full disk or a locked
  file: the error is logged, and the draft is made with the TED and
  national tenders that were read. The notices are read again next run.
- `json-pretty` (and the Text actions palette) no longer changes the data
  (issue #149): numbers are kept as written (`1e400` used to become the
  invalid `Infinity`, `12345678901234567.89` a rounded float), `NaN` and
  `Infinity` are reported as not JSON, a key repeated in one object is kept
  and a `NOTE:` says so (it used to drop all but the last), and non-ASCII
  text is no longer turned into `\uXXXX` escapes (a lone surrogate such as
  `\ud83d` stays escaped). A repair no longer returns a later or inner
  value: after a whole JSON value and more text (`{"a": 1} see [1]` became
  `[1]`), in truncated JSON (`{"items": [1, 2, 3]` became `[1,2,3]`) or
  after broken JSON - those are now errors.
- `translate`: with nothing highlighted it sent whatever was on the
  clipboard (a copied password, too) to Claude. Now nothing is sent and
  the window says nothing is highlighted (issue #150). Elsewhere than on
  Windows, where it could only read the clipboard, `translate` now says it
  works only on Windows.
- `translate`: a result in a language that isn't one of yours could still
  be added with Enter. It can't any more (issue #150).
- `vocab-digest`: a damaged line in `vocabulary.jsonl` was deleted the next
  time the file was rewritten. It is now kept as it is, and a pick whose
  copied sentence holds a Unicode line separator (U+2028) is no longer
  split in two (issue #150).
- `vocab-digest`: a word whose letters also appear in an escape (`amp` in
  "Rock & roll ... amp") was put in bold inside `&amp;` (issue #150).
- `vocab-digest`: an error in the scheduled run was lost, and a failure to
  mark the words sent after the email went out stopped the other languages
  without a log line. Both are logged now, and the other languages still
  go (issue #150).
- Boring admin: two rows for one command (hotkeys) or one language code
  (languages, levels) were merged into one on saving, and the other was
  lost without a word. Such rows are now shown as an error and block
  saving (issue #156).
- `summarizator`: a language-detection reply that is not one word
  ("The text is written in English.") gave "The" as the output language.
  Such a reply is now ignored, and the summary is written in the
  document's own language (issue #156).
- `vocab-digest`: no email came on a morning the laptop slept through -
  it woke for a moment, the task started and was suspended with it, and
  Windows stopped it without trying again that day. The task now also
  starts on logon and on unlock; the digest still goes out once a day and
  not before `vocab.digestTime`. An existing task gets the new triggers on
  its next run, or re-run `boring-setup vocab`.
- `summarizator`: an English book was summarized in Slovak. With the
  default `summarizator.language: document`, a short first call now detects
  the document's language and requests it explicitly. See issue #87.
- `summarizator`: the `Summary` / `Next actions` headings are now written in
  the output language too (e.g. `Zhrnutie` / `Ďalšie kroky` for a Slovak
  document) - they used to stay in English.
- File Explorer "Boring" menu: file types with their own items (`.jpg`,
  `.png`, `.mp4`, `.msg`, ...) showed only the general items (Move to...,
  Rename with date) - "Invert to negative", "Extract mp3", the EXIF rename
  etc. were missing. Both submenus were registered under the same key name,
  and Explorer merged them into one entry using the other one's items.
  Those types now get one complete submenu of their own, and the general
  one is hidden for them. Re-run `setup_explorer_menu.py` to apply.
- `stats` no longer lists `noop`. The test-only command recorded its own
  usage, and the `batch` end-to-end test runs it as a real subprocess -
  which doesn't inherit the test suite's temp-home isolation - so every
  test run wrote two `noop` entries into the real `usage.jsonl`, pushing it
  to the top of the report. `noop` no longer records usage, and `stats`
  filters out entries it already wrote.
- `requires-python` is now `>=3.12,<3.13` (was unbounded `>=3.12`), and a
  new `.python-version` file pins `uv sync`/`uv run` to 3.12 by default,
  downloading it automatically if the machine doesn't have it. Without
  this, a fresh machine whose only installed Python was newer (e.g. 3.14)
  would have `uv` resolve against it, then fail installing `quickjs` -
  its prebuilt Windows wheels only go up to 3.12, so anything newer falls
  back to compiling from source and needs MSVC Build Tools. Hit for real
  setting up a second machine.
- `background` no longer stretches wallpaper pictures outside the screen.
- `background <color>` no longer turns the desktop black regardless of the
  requested color.
- `pinterest` no longer sends a mangled request URL (`requests.get(url,
  "xml")` was passing `"xml"` as `params`, not a format hint).
- `mapit`, `negative`, and `openwebs` handle their expected failure modes
  (empty clipboard, non-image files, unconfigured groups) with a clear
  message instead of crashing.
