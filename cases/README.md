# Boring stuff - manual

Boring Stuff is a personal collection of small command-line utilities that
take care of repetitive, everyday tasks - clipboard conversions, quick web
lookups, image tweaks, downloads, and more - so you don't have to do them by
hand every time.

**Windows only.** `background`, this taskbar setup, and `clipsave` depend on
`pywin32` and won't work on macOS or Linux.

## Configuration

All commands share one config file, `~/.boring-stuff/BoringStuff.yml`. Every
key the commands read is listed, with its default and check, in
[core/configuration/settings.py](../core/configuration/settings.py). A
required value is asked for on first use and saved. Comments you add to the
file (`# ...`) stay in place, along with the key order and blank lines, when
a command saves a value.

## Switching commands off on this device

Every command is allowed by default. A command that isn't allowed on this
machine (e.g. because of a company policy) can be switched off in **Boring
admin -> Commands**, or by hand in `~/.boring-stuff/BoringStuff.yml`:

    policy:
      disabled:
      - yt
      - summarizator

A switched-off command prints `<command>: not allowed to run on this
device`, exits with code 1 and does nothing else (no usage is recorded) -
however it's started: from a terminal, the Explorer menu, Send to, the
taskbar Jump List or a `batch` queue (where it's logged as a failed line);
the scheduled `batch` run doesn't start when `batch` is switched off. A
windowed app shows the message in a message box. Menu entries stay
visible. `boring-admin` can't be switched off - it's how commands are
switched back on. A missing or unreadable config switches nothing off.

This is a convenience switch for following a policy, not a security
control: whoever can edit the YAML can switch a command back on. See issue
#103.

## Usage tracking

Every command (except the test-only `noop`) records one line to
`~/.boring-stuff/usage.jsonl` each time
it runs (command name + timestamp) - purely local, never sent anywhere.
Only the last 10 calendar weeks are kept; older entries are pruned
automatically. See the `stats` command below to view it.

## Add Boring Stuff to Taskbar in windows
A pinned taskbar shortcut ("B" icon): left-click runs `clipsave`, right-click
shows a Jump List menu with **Boring admin** and **Text actions** first,
then `b64d`/`b64e`/`qr`/`qrd`/`background`/`json-pretty` (pretty-print and
minify)/`email-extract` - hover any item to see the command it runs. Boring
admin and Text actions open their window with no console; each of the others opens a terminal window that shows the result
and closes itself after 60 seconds.

One-time setup:

    boring-setup taskbar

Then, in the folder it prints (`%USERPROFILE%\.boring-stuff`), right-click
`Boring.lnk` and choose "Pin to taskbar". Safe to re-run any time - it
refreshes the icon, the launchers and the Jump List tasks in place (e.g.
after pulling an update that renames or adds a taskbar-registered command,
or after moving or reinstalling Boring Stuff). If Boring is already pinned,
the pinned icon is updated too.

**Last week's favourites (issue #53).** Below a separator, the Jump List
ends with last week's 3 most-used commands (from `usage.jsonl`, Monday to
Sunday). A scheduled task, `BoringStuffJumpListRefresh`, set up by
`boring-setup taskbar`, updates them every Monday at 06:00 - or as soon as
the PC is on, if it was off. It only changes them after a busy week: more
than 3 different commands and more than 50 runs. After a quieter week the
list stays as it is. A command that is among the 3 leaves its usual place
higher up, so nothing shows twice. Any command can get there; one that
needs arguments (a file, a URL) opens its console with its usage message.
The 3 are kept in `%USERPROFILE%\.boring-stuff\jumplist-top.json`, so a
re-run of the setup keeps them; each Monday run writes a line to
`jumplist-refresh.log` there.

The items start small `.bat` launchers that setup writes to
`%USERPROFILE%\.boring-stuff\wrappers`, pointing at the commands of the
install that ran it (a git clone's `.venv\Scripts`, or the
`uv tool install` folder).

To remove it:

    boring-setup taskbar --uninstall

Removes the Jump List registration, the shortcut, the launchers, the icon and the weekly task (leaves your
`BoringStuff.yml` config untouched). Right-click the taskbar icon and choose
"Unpin from taskbar" afterward - Windows doesn't expose an API to do that
part programmatically.

## Add Boring Stuff to the File Explorer right-click menu

A "Boring" submenu, on files: `move-to` (share/output), `daterename` plus
`negative`, `shrink` (pictures and videos), `mp4to3`, `splitfiles`
(`.mp4`, `.pdf`), `email-extract`, `summarizator` (documents), `epubconvert`
(`.epub`), `daterename --exif` and `daterename --sent` (`.msg`) (the last 9
only appear on their relevant file types);
on folders: `move-to` (share/output), `makezip`, `joinfiles`,
`daterename` (all three modes) and `email-extract`.
With several files selected, Windows starts the command once per file, each
in its own window - for a folder of e-mails, right-click the folder instead.
Registered under `HKCU` (not `HKLM`/`HKCR`), so no admin elevation is
needed.

**Windows 11 note:** its redesigned context menu hides classic entries
like these under "Show more options" (or Shift+right-click) by default -
that's a known, accepted limitation, not a bug.

One-time setup:

    boring-setup explorer-menu

Safe to re-run any time - it re-registers the menu and rewrites its
launchers (in `%USERPROFILE%\.boring-stuff\wrappers`, like the taskbar's)
in place. Re-run it after moving or reinstalling Boring Stuff.

To remove it:

    boring-setup explorer-menu --uninstall

## Global hotkeys

Start a command from anywhere with a keyboard shortcut - most useful for
the clipboard commands (`clipsave`, `b64d` / `b64e`, `qr` / `qrd`, `json-pretty`,
`text-actions`, `translate`). The
hotkeys go in `BoringStuff.yml` (or in Boring admin, section **Hotkeys**),
in AutoHotkey notation - `^` Ctrl, `!` Alt, `+` Shift, `#` Win, then one
key (a letter, a digit, `F1`-`F24`, `Space`, `Home`, ...):

    hotkeys:
      clipsave: "^!s"   # Ctrl+Alt+S
      b64d: "^!d"

Needs [AutoHotkey v2](https://www.autohotkey.com) (`winget install
AutoHotkey.AutoHotkey`), which Boring Stuff doesn't install. Then:

    boring-setup hotkeys

It writes `%USERPROFILE%\.boring-stuff\boring-stuff.ahk`, adds a shortcut
to the Startup folder so the hotkeys work after every logon, and starts
them now. Re-run it after changing the hotkeys. It refuses an unknown
command, an invalid hotkey, a hotkey used twice and a command switched off
on this device. With no hotkeys set, it removes them.

It also warns about a hotkey that Windows or another program has already
registered (e.g. `#e` Win+E, `#v` Win+V, `^+Esc` Ctrl+Shift+Esc) - pick
another one, or keep it if overriding is what you want. It can't see a
shortcut that works only inside an application (Ctrl+S in an editor), so
`^!` Ctrl+Alt or `^!+` Ctrl+Alt+Shift combinations are the safest.

The hotkeys are also shown next to the command names: in the Explorer
menu (`Make a zip version (Ctrl+Alt+Z)`), the taskbar Jump List
(`Decode base64 (b64d, Ctrl+Alt+D)`) and Boring admin's Commands section.
`boring-setup hotkeys` (and `--uninstall`) refreshes the Explorer menu and
the Jump List, where they're set up. An item that runs a command with an
option of its own (`Move to share`, `Minify JSON`) doesn't show it - the
hotkey runs the command without options.

No Python process keeps running - AutoHotkey listens for the keys. A
console command runs hidden and gets no input: one that would ask for a
missing setting (e.g. `background` the first time) stops instead of
waiting, so run it once from a terminal first. A command with a window of
its own (`boring-admin`) opens as usual.

To remove them:

    boring-setup hotkeys --uninstall

## Available scripts

### cases/devs

#### B64d / B64e
Base64 decode/encode the clipboard's text, in place - result goes straight
back onto the clipboard, no files, no arguments.

Run command:

    b64d   (decode)
    b64e   (encode)

If the clipboard isn't valid base64 (for `b64d`), or is empty, prints a
message and exits non-zero without touching the clipboard.

#### Batch
Run a queued list of commands from `<cloud.folder>/toProcess.txt`, one at a
time, sequentially - the next command only starts once the previous one has
fully exited. Blank lines and lines starting with `#` are skipped. A
failing command is logged and the run continues with the next line.

Each command's line is removed from the queue as it completes (success or
failure), rewritten atomically after every command - a re-run picks up
where the last one stopped instead of re-running everything. Lines you add
during a run wait for the next one. Keep the file in UTF-8: if it is saved in
another encoding during a run, the run goes on, but the finished commands stay
in the queue. `batch` lists them at the end and in `<date>_errors_logs.txt`.

**Only listed commands run.** The queue lives in a cloud-synced folder, so
anyone who can write to that folder must not be able to run just anything
on this PC. Each line is split into words without a shell - quotes group
words with spaces, but pipes, redirects, `&` and `%VARIABLES%` mean
nothing. The first word must be one of `yt`, `summarizator` or `noop`, and
it is started from the folder Boring Stuff is installed in
(`.venv\Scripts` in a git clone), never looked up on `PATH`. Commands that
change this PC or start `batch` again (`batch`, `batch-schedule`,
`boring-setup`, `config-backup`, `prune-branches`, `background`) are never
on the list, and neither is `move-to` (`move-to -s <folder>` would move
local files into the shared cloud folder). Any other line (`git pull`,
`move-to ...`, `del ...`) is not run: it goes to the errors log with the
reason, and the queue continues. `batch --dry-run` marks such lines in
advance. A queued command can't start `batch` or `batch-schedule --run`
itself: they refuse to start inside a queued run (`BORING_STUFF_IN_BATCH`).
A queued `summarizator` reads only files inside the cloud folder (full
paths; `--collect` is refused), and a queued `yt` uses no browser cookies
(`--browser` is refused).

    yt https://youtu.be/... -c                    runs, without browser cookies
    summarizator "G:\My Drive\boring-stuff\a.pdf"  runs - inside the cloud folder
    summarizator "C:\My Files\report.pdf"         not run - outside the cloud folder
    git pull                                      not run - not on the list
    move-to -s C:\Users\me\Documents              not run - not on the list

Run command:

    batch             run the queue
    batch --dry-run   list what would run, without touching anything

Logging, per calendar day, in `<cloud.folder>/logs/` (created if missing,
always appended to):

    <yyyy-mm-dd>_processed.txt        one line per successful command
    <yyyy-mm-dd>_errors.txt           one line per failed command (verbatim -
                                       can be renamed to toProcess.txt to
                                       retry just the failures)
    <yyyy-mm-dd>_errors_logs.txt      a diagnostics block per failure
                                       (timestamp, command, exit code, stderr,
                                       and stdout when non-empty)

Uses the same `cloud.folder` config as `move-to`/`yt -c` (see
"Add Boring Stuff to the File Explorer right-click menu" above) - no
separate config of its own.

#### Batch-schedule
Opt-in daily scheduler for `batch`, via a Windows Scheduled Task. **Nothing
is scheduled by default** - no task exists until this is run explicitly,
and neither `uv sync` nor `setup.ps1` ever registers one.

Run command:

    batch-schedule              register (or refresh) the daily task
    batch-schedule --status     show whether the task exists, its current
                                 trigger, the configured time, and its next run
    batch-schedule --uninstall  remove the task (leaves BoringStuff.yml
                                 untouched, matching setup_taskbar_icon.py)

If the machine is off or asleep at the scheduled time, that day's run is
simply skipped - no wake, no catch-up. The task runs "only when logged on"
(no Windows password is ever stored), and its action runs quietly via
`pythonw.exe` - no console window appears overnight. Everything it does is
recorded in `<cloud.folder>/logs/` per `batch` above.

Configuration (in `~/.boring-stuff/BoringStuff.yml`) - prompted for and
saved automatically on first use. 24-hour `HH:MM:SS`, seconds always
`00` - Windows Task Scheduler has no finer precision, so anything else is
rejected:

    batch:
      scheduleTime: "03:00:00"

**One-run delay on a config change:** the scheduled run re-reads
`batch.scheduleTime` each time and updates its own trigger if it's drifted
from the task, but only *after* that run - changing `03:00:00` to
`01:00:00` means tonight's run still fires at 3 AM, notices the change,
and only starts firing at 1 AM the night after. Re-running `batch-schedule`
directly applies a new time immediately instead of waiting for that.

#### Boring-addon
Add commands from another git repository, public or private, to a git clone
of Boring Stuff: your own scripts that don't belong in this repository, or
someone else's. The addon is cloned into `addons/`, which Git ignores, and
installed beside the other commands.

Run command:

    boring-addon add <repo address>   clone and install (asks first; -y doesn't)
    boring-addon update [name]        pull and install the changes
    boring-addon list                 the addons and their commands
    boring-addon remove <name>        uninstall and delete the clone (asks first)
    boring-addon sync                 install every addon in addons/ again

An addon's commands can be switched off, have a hotkey and have settings in
Boring admin, like the others; `batch` doesn't run them. **An addon runs with
your rights - add only ones you trust.**

- An addon that uses a command name or a setting that already exists, or
  needs another version of a package Boring Stuff uses, isn't added. Neither
  is one that would stop an addon you already have.
- If Boring Stuff later gets a command that an addon has too, that addon is
  no longer installed, and `boring-addon` says so.
- One that stops working later is reported and skipped; the other commands
  go on.
- If a new version doesn't work, `update` goes back to the old one.
- `remove` refuses while the clone has changes that aren't pushed. If a
  terminal is open in the clone, close it and run `remove` again.
- A plain `uv sync` uninstalls the addons. `setup.ps1` installs them again,
  and so does `uv run boring-addon sync`.

[examples/hello-addon](../examples/hello-addon) is the smallest addon: one
command with one setting. `core/addons.py` says what an addon can add.

#### Boring-setup
Set up (or remove) the Windows integration: the taskbar icon with its Jump
List, the Boring submenu in the Explorer right-click menu, and the global
hotkeys. Works the same from a git clone and after `uv tool install` - see
the setup sections above.

Run command:

    boring-setup taskbar [--uninstall]
    boring-setup explorer-menu [--uninstall]
    boring-setup hotkeys [--uninstall]
    boring-setup vocab [--uninstall]     (the morning vocab-digest task)
    boring-setup leadsAT [--uninstall]   (the daily leadsAT task)
    boring-setup leadsSK [--uninstall]   (the daily leadsSK task)
    boring-setup leadsESA [--uninstall]  (the daily leadsESA task)

An addon can add targets of its own; `boring-setup --help` lists them all.

#### Config-backup
Backs up the boring-stuff settings to the cloud folder and restores them,
so a new computer doesn't have to answer every config prompt again, and
losing `~/.boring-stuff` loses nothing.

Run command:

    config-backup                       copy BoringStuff.yml and usage.jsonl to
                                        <cloud.folder>/config-backup/<computer>/
    config-backup --list                the backups, by computer and date
    config-backup --restore             copy this computer's newest backup back
    config-backup --restore --from PC2  ... or another computer's

Each backup is a timestamped copy (`BoringStuff_2026-11-30_03-00-00.yml`,
`usage_2026-11-30_03-00-00.jsonl`) plus a latest copy of each file
(`BoringStuff_latest.yml`, `usage_latest.jsonl`). The newest 5 timestamped
copies are kept per computer, older ones are deleted. Every computer has its
own subfolder, so two machines never overwrite each other's backups.

`--restore` shows what it will restore and asks before overwriting; the
current local files are saved as `BoringStuff.yml.bak` / `usage.jsonl.bak`
first. A config restored from another computer may name that computer's
folders (`cloud.folder`, the wallpaper folder) - check them in Boring admin.
On a new computer, set `cloud.folder` first (the command asks for it), then
run `config-backup --restore --from <old computer>`.

To back up every night, add a `config-backup` line to
`<cloud.folder>/toProcess.txt` and schedule `batch` (see above).

Configuration: the same `cloud.folder` as `move-to` / `yt -c`.

#### Json-pretty
Pretty-print (or minify) the clipboard's JSON text, in place - result goes
straight back onto the clipboard, no files.

Run command:

    json-pretty            (pretty-print, 2-space indent)
    json-pretty --minify   (minify)
    json-pretty --strict   (no automatic repairs)

Text that isn't valid JSON because of a well-known mistake is repaired
first, and the console says `REPAIRED:` with a list of what was changed:
Jira/Confluence markup (`{{ ... }}`, `\{`, `{code}`, `{noformat}`), a
Markdown code fence, trailing commas, comments, single or smart quotes,
unquoted keys, Python's `True`/`False`/`None`, and text before or after the
JSON. Text inside string values is never changed; broken structure
(missing brackets or commas, several JSON values) is not guessed at. See
issue #95.

Nothing in the data is changed on the way (issue #149): numbers are kept
exactly as written (`1e400`, `12345678901234567.89`, `1.50`), text such as
`Žilina` stays as it is (no `\u017d` escapes), and a key used twice in one
object is kept twice - the console says `NOTE:` with the key. `NaN` and
`Infinity` aren't JSON and are reported as an `ERROR:`.

If the clipboard isn't valid JSON (even after the repairs), or is empty, it prints an upper-case
`ERROR:` message and exits non-zero without touching the clipboard. For
invalid JSON the message shows the line and column with a `^` marker under
the problem, and a likely cause where it recognizes one: Jira/Confluence
markup (`{{ ... }}`, `\{`), single quotes, a trailing comma, comments,
unquoted keys, Python's `True`/`False`/`None`, or extra text before or after
the JSON. See issue #93.

#### Noop
Does nothing and exits `0`, ignoring any arguments; `noop --fail` writes a
message to stderr and exits `1`. Exists purely to exercise `batch`'s
success/failure paths against a real subprocess in tests - not meant to be
run directly for any other reason. Not recorded in usage tracking, and never
shown by `stats`.

Run command:

    noop
    noop --fail

#### Prune-branches
Delete branches already merged into origin's default branch (master/main).
Run from inside whichever repo you want to clean up - not specific to
boring-stuff.

Run command:

    prune-branches                    (local, dry run - lists what would be deleted)
    prune-branches --yes              (local, actually deletes them)
    prune-branches --remote           (origin, dry run)
    prune-branches --remote --yes     (origin, actually deletes them)

Fetches from origin first (with `--prune`, so stale remote-tracking refs
don't linger) so the merged-status check reflects branches merged remotely
(e.g. via a squash-merged PR), even if your local default branch hasn't
been updated yet. Local deletion only removes branches git itself considers
safe to delete (`git branch -d`, not `-D`); `--remote` deletes branches on
origin via `git push origin --delete` - only ever branches already
confirmed merged, but a real, visible-to-everyone deletion, so double-check
the dry-run list first.

#### Qr
Turn the clipboard's text (a URL, a Wi-Fi string, any text) into a QR code
and put the QR **image** back in the clipboard, ready to paste into
Outlook, Word, Teams or an image editor. No file is written. See issue
#178.

Run command (or **QR code from clipboard** in the taskbar Jump List, or
**QR code from text** in Text actions):

    qr

It prints `QR code of N characters copied to clipboard.` The code is black
on white, 10 px per module with the standard 4-module white border, error
correction M, and text beyond ASCII is encoded as UTF-8. A QR code holds at
most about 2,331 bytes of text; longer text, an empty clipboard or one
without text (an image, files) prints a message, leaves the clipboard
alone and exits 1. After it the clipboard holds an image, not text.
`qrd` reads a QR code back.

#### Qrd
Read the QR code in an image in the clipboard - a screenshot (Win+Shift+S),
a picture copied from a browser, Teams or a PDF - and copy its text to the
clipboard. The reverse of `qr`. See issue #179.

Run command (or **Read QR code from clipboard** in the taskbar Jump List):

    qrd

It prints `QR code decoded and copied to clipboard:` and the text.

- Copied image files (Explorer, Ctrl+C) work too: the first image file is
  read.
- Several QR codes in one image are all read, top to bottom and left to
  right: the clipboard gets one per line, and the printout numbers them.
- A link is only copied, never opened.
- Control characters and bidi controls, which could make the console show
  another text than the one copied, are printed as escapes (`\r`, `\x1b`,
  `\u202e`), with the note `(contains control characters, shown escaped)`.
  Normal line breaks (e.g. in a vCard) are printed as line breaks. The
  clipboard always gets the text exactly as decoded.
- No image in the clipboard (text, other files), an image without a
  readable QR code, or a code that holds binary data rather than text:
  it prints why, leaves the clipboard alone and exits 1. For a code it
  can't find, crop closer or copy a bigger picture.

It reads QR codes only (not EAN or other barcodes), with the
[zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) library. It isn't in
Text actions, which runs only on text.

#### Stats
Print how often each boring-stuff command has been used - overall, and
broken down by calendar week (Monday-Sunday) - from the last 10 weeks of
data recorded in `~/.boring-stuff/usage.jsonl` (see "Usage tracking"
above).

Run command:

    stats

#### Summarizator
Summarize a text document and suggest next actions, via a dedicated Claude
agent (`cases/devs/summarizator_agent.md`) - the most important information
as bullet points, plus a checklist of follow-ups.

Run command:

    summarizator <file> [<file> ...]

Supported types:

| Kind | Extensions | What is read |
|---|---|---|
| Documents | `.txt`, `.md`, `.pdf`, `.docx`, `.odt`, `.rtf`, `.html`, `.htm` | the text (HTML: visible text only) |
| E-mails | `.msg`, `.eml` | `From`/`To`/`Cc`/`Date`/`Subject` plus the body; attachments are ignored |
| Subtitles | `.srt`, `.vtt` | the spoken lines only (no cue numbers or timestamps) |
| Logs, data | `.log`, `.json`, `.xml`, `.yaml`, `.yml` | line by line |
| Tables | `.csv`, `.xlsx` | every row (every sheet), cells separated by ` | ` |
| Presentations | `.pptx` | every slide's text in order, plus speaker notes |
| E-books | `.epub` | title, author and the chapters in reading order (see below) |

The agent is told what kind of file it reads (a log is summarized as what
happened and what to fix, a table as what the data shows, ...) and how big
the whole file is. Old binary `.doc`/`.xls`/`.ppt`, images and scanned PDFs
without a text layer are not supported.

The result is printed and saved beside the original as
`<name> - summary.md` (an existing one is never overwritten - a `(1)`,
`(2)`, ... suffix is added). The original document is never modified.

**Needs the Claude Code CLI** (`claude`) installed and signed in - it runs
`claude -p --agent summarizator` in headless mode with your own login (no
API key), with all tools disabled so the document can't make it do
anything but summarize. **Privacy:** the document's text is sent to
Anthropic - fine for personal files, think before running it on
confidential work documents.

A long document is split automatically (PDFs between pages, other types
between paragraphs/headings): the parts are summarized up to 4 at a time,
then the part summaries are combined, and the saved summary says how many
parts it took. The console shows the progress - reading, the document's
size, each finished part with its time, and the total time (a 247-page book
takes about 2 minutes). A document that would need more than
`summarizator.maxParts` parts is refused before anything is sent.

With the default language setting, a short first call detects the
document's language (printed as `Language: ...`), and that language is then
requested explicitly - asking for "the document's own language" alone was
not reliable on long documents.

**E-books** (`.epub`, issue #82) are read with the standard library: the
title and author from the book's metadata, and the chapters in reading
order (pages with almost no text - a cover, a "Part One" separator - are
skipped). A short book is one call, like any other document. A longer book
is summarized **chapter by chapter** - one call per chapter (a chapter
that's too long is split at paragraphs), up to 4 at a time - and then one
more call combines the chapter summaries into the book's summary. For a
book, next actions are practical takeaways (or none, for fiction). The
saved summary has the book's summary followed by a `Chapters` section with
every chapter's summary. Before starting, the console shows the title,
author, number of chapters and number of calls:

    The Book.epub - "The Book" by Some Author - 23 chapters, 25 calls

**A book summary makes many calls** - one per chapter, plus the combining
call and the language detection - so it takes a while and uses a fair share
of your Claude usage. No question is asked, so it also runs from a `batch`
queue. `summarizator.maxParts` (default 50) counts the chapters plus the
extra parts of split chapters; a longer book is refused before anything is
sent, with a note to raise the limit. DRM-protected books can't be read and
are refused with a message. Other e-book formats (`.mobi`, `.azw3`, ...) can
be converted to `.epub` with calibre first. With several files, an `.epub`
is summarized like any other document (by size, not by chapter).

**Several files into one summary** (issue #85) - e.g. a contract, its annex
and the e-mail about them:

    summarizator "Contract.pdf" "Annex A.docx" "Re contract.msg"

- Every file is checked on its own: an unsupported type, a missing file or a
  file without extractable text is **skipped** and listed in the console
  with the reason - that's not a failure. Nothing left -> a message and a
  non-zero exit; exactly one file left -> the same as `summarizator <file>`.
- The files are processed in alphabetical order. Each is summarized on its
  own (a long one split into parts as usual - all parts of all files run up
  to 4 at a time), then one more call combines the per-file summaries.
- The result is saved as `summary_yyyy_mm_dd___HH_mm_ss.md` in the files'
  folder (the first file's folder if they come from several), never
  overwriting an existing one. It has four sections: the analyzed files
  (full paths if from several folders), the common summary, the common next
  actions, and a short summary per file. Skipped files are only listed in
  the console.
- `summarizator.maxParts` limits the parts of **all** files together.
- With more than one file, paths with spaces must be quoted. A single
  unquoted path with spaces still works as before.

In the File Explorer:

- **Boring menu** - "Summarize (summarizator)" on the supported types. With
  several files selected, Windows starts the command once per file; the
  first one collects the others' paths for about a second and makes **one**
  combined summary, the others hand their path over and close their window
  at once (`--collect`, used only by the menu wrapper). So the menu item
  waits about a second longer, even for a single file. With a selection that
  also contains unsupported types, Explorer decides by the file you
  right-click whether the item is shown and for which files it runs - use
  "Send to" for mixed selections. Explorer may also refuse or ask for
  confirmation with more than 15 selected files.
- **Send to -> "Boring - Summarize"** - offered for every file type, and all
  selected files go to one summary (unsupported ones are skipped). A very
  large selection can hit the Windows command-line length limit.

Both are set up by `boring-setup explorer-menu` (`--uninstall` removes them).

Optional configuration (in `~/.boring-stuff/BoringStuff.yml`) - a missing
key just uses the default, without prompting:

    summarizator:
      language: document   # default: the document's own language; or e.g. slovak
      maxParts: 50         # default: 50

### cases/git

#### Gitconfig
Not available as a command yet - [git/gitConfig.py](git/gitConfig.py) is
currently just a stub for per-repo git config management. See
[TODO.md](../TODO.md) for the planned scope.

### cases/gui

#### Boring-admin
A window for editing `~/.boring-stuff/BoringStuff.yml` instead of the raw
YAML (customtkinter: light/dark/system theme, rounded controls).

Run command (or **Boring admin** in the taskbar Jump List):

    boring-admin

It's a windowed app (`[project.gui-scripts]`): `boring-admin.exe` starts
with no console window. Only one window opens - starting it again brings the
open window to the front. An error that stops it is shown in a message box.

- One section per command (Cloud, Summarizator, Wallpaper, ...) built from
  the settings registry (`core/configuration/settings.py`): each setting
  shows its label, key, description, the commands that use it and a control
  for its type - a folder gets **Browse...**, a number **-**/**+**, a URL
  **Open**, a date format a live file-name preview, the hotkeys and the
  vocabulary languages and levels one row each, the summary language a list (document/slovak/english/czech/german)
  that also takes any other language.
- A setting that isn't in the file shows its default and is tagged
  `default`; **Reset to default** removes the key from the file again.
- Keys the registry doesn't know are under **Other** - they can be edited,
  not added or deleted. Lists and yes/no values there are shown read-only.
- **Notes** are YAML comments: the comment above a key (or at the end of
  its line) is shown under it and can be edited, and is written back as a
  comment above the key. Comments elsewhere in the file are kept as they
  are.
- Values are checked as you type (red border and message); a changed
  invalid value blocks **Save** (Ctrl+S). A value that was already in the
  file - a folder on a disconnected drive - is flagged but doesn't block
  saving other changes.
- Saving keeps the previous file as `BoringStuff.yml.bak` (the last one
  only) and writes atomically. If another program changed the file since it
  was opened, Boring admin asks whether to overwrite it or reload.
- **Search** finds settings by label, key or description; **Open YAML**
  opens the file itself, **Reload** re-reads it.
- **Commands** has a switch for every installed command - see "Switching
  commands off on this device" above.

See issue #98.

#### Text-actions
A small window that runs a text command on the clipboard's text, with a
preview of the result before anything is written - decode or encode
base64, a QR code, pretty-print or minify JSON. See issue #121.

Run command (or **Text actions** in the taskbar Jump List; best from a
global hotkey - see "Global hotkeys" above):

    text-actions

    hotkeys:
      text-actions: "^!t"   # Ctrl+Alt+T

- Type to filter the actions, Up/Down to pick one - the preview shows its
  result (and what a JSON repair changed).
- **Enter** puts the result in the clipboard and closes; **Esc** closes and
  changes nothing.
- An action that can't be used on the text (invalid base64, invalid JSON,
  text too long for a QR code) shows why in the preview and copies nothing.
- **QR code from text** shows the QR image in the preview, and Enter puts
  the image in the clipboard (see `qr`). The clipboard then holds an
  image, so Text actions shows no actions until you copy text again.
- With no text in the clipboard (an image, files) there are no actions.
- Coming back to the window - or starting it again, which brings the open
  window to the front - picks up a clipboard that changed meanwhile.
- Actions of a command switched off on this device are not listed. Using
  an action counts as a use of its command in `stats` (Minify JSON counts
  as `json-pretty`).

It works on the current clipboard only, with no history of its own: to run
an action on something older, pick it in your clipboard manager first
(ArsClip, Win+V), then open Text actions.

The actions are registered in `core/text_actions.py`; a command that takes
text and gives text (or an image) back gets an entry there, and its own
command keeps working on the clipboard as before.

### cases/pictures

#### Negative
Invert a picture, or every picture in a folder, to its negative, saved into
a `negative` subfolder alongside the original(s) (so re-running doesn't
invert its own output). Non-image files are skipped with a message.

Run command:

    negative [picture]                 (invert just that one picture)
    negative [directory_with_picture]  (invert every picture in the folder)

Also available from the File Explorer right-click menu on common image
files (see "Add Boring Stuff to the File Explorer right-click menu"
above).

#### Shrink
Make a smaller copy of a phone photo or video for sending by email or chat,
next to the original: `photo.jpg` -> `photo_small.jpg`. The original is
never touched; an existing copy isn't overwritten (`photo_small (1).jpg`).
See issue #76.

Run command:

    shrink [file]

It prints e.g. `12.4 MB -> 0.9 MB (-93 %)`, and says so when the copy isn't
smaller (both files are kept).

- **Pictures** (jpg, jpeg, png, webp, heic): the longest side is scaled down
  to `shrink.max_side` (never up), turned the way the camera's EXIF
  orientation says, and saved as JPEG at `shrink.jpeg_quality`. A picture
  with transparency stays PNG.
- **Videos** (mp4, mov): ffmpeg scales the longest side to at most 1280 px,
  with H.264 (`-crf 28`) and AAC audio, into an `.mp4`. Needs ffmpeg on
  `PATH`.

Also in the File Explorer right-click menu: Boring -> **Shrink for
sharing**, on the file types above.

Configuration (in `~/.boring-stuff/BoringStuff.yml`, or Boring admin ->
**Shrink**):

    shrink:
      max_side: 1920       # pixels, the longest side of a picture
      jpeg_quality: 85     # 1-95

### cases/vocab

Translate a highlighted English, German or Italian word or sentence (or
another language you set in `vocab.languages`) into Slovak, collect the words worth learning, and get them by email each
morning - one email per language. See issue #125.

**Privacy:** the highlighted text is sent to Claude. Don't use it on
confidential work text.

#### Translate
A small window by the mouse pointer with the Slovak translation of the
highlighted text - best started from a global hotkey (see "Global hotkeys"
above):

    hotkeys:
      translate: "^!p"   # Ctrl+Alt+P

Run command (a windowed app, no console): `translate`

- It copies the highlighted text (it presses Ctrl+C once the hotkey's keys
  are let go) and then puts back the text that was in the clipboard. A
  picture or files in the clipboard are not put back. What the window
  copies for Ctrl+C is what is sent to Claude: VS Code and JetBrains IDEs
  copy the whole current line when nothing is selected, so that line is
  sent too. When Ctrl+C copies nothing, nothing is sent: the window says
  nothing is highlighted, and the clipboard's own text is never
  translated (it may be a copied password). Windows only.
- A **word** (up to 3 words) shows its base form (*ging* -> *gehen*), the
  article and plural of a German or Italian noun (*der Tisch*, *pl. die
  Tische*), 1-3 Slovak meanings and an example sentence.
- A **sentence** shows its translation and the 2-3 words in it a learner at
  your level in that language (`vocab.levels`) is least likely to know. Each word's card shows the sentence (with its
  translation) and then Claude's example.
- **Enter** adds the word to today's words (Up/Down or a click picks one
  in a sentence; a word's window then closes by itself). **B** opens it in
  an online dictionary. **Esc** closes.
- **Language** shows the language Claude detected. If it's wrong (a word
  that exists in two languages), pick the right one: the window is cleared
  and the text is translated again in that language, and **Enter** adds the
  word under it - so it goes into the right email. Text in none of your
  languages is translated too; pick its language to add it. See issue #132.
- Each word shows its CEFR level (A1-C2), Claude's estimate, before its part
  of speech: "B1, podstatné meno". See issue #140.
- Claude (`claude -p`, no tools) answers in about 5 seconds - mostly starting
  Claude Code.

The words are kept in `~/.boring-stuff/vocabulary.jsonl` (sent ones stay,
marked sent). A word already waiting isn't added twice.

#### Vocab-digest
Emails the words added in translate through Outlook (classic, the account
already signed in - no password here), one email per language:
"Slovíčka - nemčina - 8. 12. 2026", with each word's base form, article,
meanings and examples: for a word from a sentence, that sentence (the word
in bold) and then Claude's example, each with its translation; for a word on
its own, Claude's example. See issue #136. A language with no new words gets no
email; with no new words at all, nothing is sent.

Each email puts the words at your level in that language (`vocab.levels`,
B1 where none is set) and one level above first, then the others by how far
they are from it, the easier one first; words without a level come last.
Nothing is left out. Each word shows its level. See issue #140.

Per language (issue #145): with `vocab.<code>.folder` set, the words are also
saved there as `YYYY-MM-DD_words_from_pc.md` (a Markdown note); a second run
the same day adds its new words to the end of that file.
`me.vocab-summary-email.<code>` - a key of its own under `me:` - sends that
language's email to another address, or none with `off`: then only the file
is saved. A language with neither an email nor a folder keeps its words
for later.

Run command:

    vocab-digest          (what is waiting, and whether the morning task is set up)
    vocab-digest --now    (send now)
    vocab-digest --fill-levels   (ask Claude for the level of words saved without one)

`--fill-levels` asks Claude once per language (per 100 words) for the words
saved before words came with a level, sent ones too, and prints how many got
one. A word Claude gives no usable level stays without one; run it again.

Each morning, once set up:

    boring-setup vocab               (--uninstall removes it)

It registers the Windows scheduled task `BoringStuffVocabDigest`, which runs
daily at `vocab.digestTime`, while you're logged on. It also starts when
you log on or unlock the PC, so a morning the PC was off or asleep (a laptop
in standby can wake for a moment, start the task and fall asleep again) is
caught up as soon as you're back. It sends once a day, and never before
`vocab.digestTime`; a day whose run failed is tried again on the next unlock.
A changed time is picked up by the next run, and a task set up before the
logon and unlock triggers is updated by it too. The words of an email that failed wait for the
next run. Messages of the morning run go to
`~/.boring-stuff/vocab-digest.log`. If Outlook isn't running, it's started
without a window and the mail is sent before it closes.

Configuration (in `~/.boring-stuff/BoringStuff.yml`, or Boring admin ->
**Me** and **Vocabulary**):

    me:
      vocab-summary-email: you@example.com   # without it: no email
      vocab-summary-email.de: "off"          # German: no email, only the file below
    vocab:
      digestTime: "07:00:00"
      de:
        folder: C:\Notes\German   # also save the German words here (empty: off)
      model: sonnet         # the Claude model translate asks
      languages:            # code: Slovak name - offered in translate, emails go in this order
        en: angličtina
        de: nemčina
        it: taliančina
      levels:               # code: your CEFR level (A1-C2); a language not listed is B1
        de: B1
        it: A2
      dictionaries:         # {word} = the base form
        en: https://dictionary.cambridge.org/dictionary/english/{word}
        de: https://www.dict.cc/?s={word}
        it: https://www.wordreference.com/itit/{word}

A language added to `vocab.languages` (e.g. `fr: francúzština`) gets a
Dictionary button once `vocab.dictionaries.fr` is set in the YAML file.

### cases/webs

#### Joinfiles
Join every file of one supported type already sitting in a folder into
one, in alphabetical filename order:

- `.m4a` -> `joined.m4a`, via ffmpeg's concat demuxer with stream copy (no
  re-encoding) - fast and lossless, but requires all the files to share a
  compatible codec/sample rate/channel layout; if they don't, ffmpeg's own
  error is what you see.
- `.pdf` -> `joined.pdf`, via `pypdf` - every page of every PDF, in order.

Run command:

    joinfiles [folder]   (join every .m4a or .pdf file in the folder)

Needs at least 2 files of the type in the folder; prints a message and
does nothing otherwise. A folder holding both `.m4a` and `.pdf` files is
refused with a message - move the files to join into a folder of their
own. Output goes to `<folder>/joined.<ext>` - one already there from a
previous run is excluded from the *input* set (so a re-run doesn't fold
last run's output back into the next one) and then overwritten. Source
files are left untouched. Prints each file's name in the order it was
joined, then the output path.

Also available as "Join files (joinfiles)" in the File Explorer
right-click menu on folders - e.g. on the `<name> - parts` folder
`splitfiles` writes, to put a split file back together.

#### LeadsAT
New public IT tenders in Austria (focus: Vienna) from TED, the EU's
Tenders Electronic Daily, and from the Austrian national notices on
data.gv.at, as an Outlook **draft** with a CSV attached (issues #163,
#165). Nothing is sent: the draft waits in Outlook's Drafts folder,
subject `Summary leads for AT YYYY-MM-DD`, with `leadsAT.recipients` filled
in. Once a week a second draft, `Summary awards for AT YYYY-MM-DD`, shows
who won such tenders in the last 12 months.

Run command:

    leadsAT                 (search and make the draft now)
    leadsAT --lookback 30   (search the last 30 days instead of leadsAT.lookbackDays)
    leadsAT --dry-run       (print the list - no draft, nothing remembered)
    leadsAT --no-summary    (no Claude calls - TED's own description, no go/no-go)
    leadsAT --awards        (the award report now; with --dry-run printed only)
    leadsAT --status        (sources, query, keywords, go/no-go, AI cost and the daily task)

It asks TED's anonymous Search API v3 (no key needed) for
`leadsAT.query` - by default Austrian buyers, the CPV codes in
`leadsAT.cpv` (72000000 IT services, 48000000 software, sub-codes
included), open competitions - OR the same CPV codes performed in Vienna
(NUTS AT13) whoever the buyer is, published in the last
`leadsAT.lookbackDays` days (default 3). Each tender's score is how many of
`leadsAT.keywords` its title has (whole words, any case). The draft lists
the tenders by score, then submission deadline, with title and TED link,
a **Summary**, buyer, deadline, estimated value, procedure and CPV codes,
and marks the ones performed in Vienna. The Summary is written by Claude
(`claude -p`, model `leadsAT.model`, one call per 15 tenders) from the
tender's own description on TED, usually German: one English sentence on
what is to be delivered, the roles asked for and the technologies named.
Only the public tender text is sent. When Claude isn't installed or fails,
the Summary shows the start of TED's description instead and the draft is
made all the same. The attached CSV has the same data for Excel (`;`
between columns, UTF-8), with Summary, Roles and Technologies in columns
of their own.

A tender that was in a draft is remembered in
`~/.boring-stuff/leadsAT-seen.json` (for a year) and never shown again, so
a second run the same day adds nothing. With nothing new, no draft is made
- or a one-line "no new tenders" draft with `leadsAT.emptyDraft: on`. When
TED can't be reached or answers with an error (a rate limit or server
error is retried 3 times, waiting longer each time), no draft is made and
nothing is remembered: a half list is never drafted. Change the query,
CPV codes, keywords or recipients in `BoringStuff.yml` (or Boring admin) -
no code change. Needs Outlook (classic) on Windows; `--dry-run` works
anywhere.

**National notices.** Tenders below the EU thresholds aren't on TED. Under
BVergG 2018 every Austrian contracting authority (or its e-procurement
portal) publishes its notices in a *Kerndatenquelle*, an XML list
registered on data.gv.at; each notice is an eForms XML. leadsAT finds the
sources through data.gv.at's catalogue search, reads each list and fetches
the notices changed in the lookback window, keeping the CPV codes of
`leadsAT.cpv`. They join the same draft, marked `AT-national` (TED's are
`TED`, also in the CSV's Source column). A tender in both is shown once,
from TED: same eForms procedure or notice id, or the same title and buyer.
A notice already read comes from `~/.boring-stuff/leadsAT-national-cache.json`.
A source that can't be read is logged (`National source skipped - ...`)
and skipped; when data.gv.at itself can't be searched, the draft has the
TED tenders only. `leadsAT.sources` (`ted national`) switches either off.

**Go/no-go.** A tender whose score reaches `leadsAT.goNoGoScore` (default
2; 0 is off) gets an AI go/no-go in the draft and the CSV: leadsAT
downloads what anyone can open without signing in - TED's notice PDF, the
page the notice gives for the documents and up to 3 PDFs linked from it on
the same site - and Claude fills in a fixed template (scope, roles and
skills, eligibility, lots, deadlines, evaluation) and rates the fit
against the team's skills matrix: **Go**, **Maybe** or **No-go**, with a
reason. A page that asks for a password is left out; nothing is ever
registered or signed in to. The skills matrix is a YAML file outside the
repository - `~/.boring-stuff/leadsAT-skills.yml`, or `leadsAT.skillsFile`
- for example:

    team-size: 12
    roles: [Java developer, Solution architect, Scrum master, Data engineer]
    technologies: [Java, Spring, Azure, Kubernetes, Python, ARIS]
    references: [Public sector Austria, Energy, Banking]
    german: C1
    no-go: [hardware delivery, on-site 100% outside Vienna]

Without one every verdict is Maybe. The downloaded documents and the
result are kept in `~/.boring-stuff/leadsAT-docs/<source>-<notice>-<hash>/`,
and a tender rated once is not sent to Claude again. An address from a
notice is fetched only when its host resolves to public addresses, and
every redirect is checked before it is followed: nothing is fetched from
this PC or the local network.

**AI cost cap.** Every Claude call (summaries and go/no-go) runs with
`--output-format json`, whose `total_cost_usd` is added up per month in
`~/.boring-stuff/leadsAT-ai-cost.json`. Once the month reaches
`leadsAT.aiMonthlyCapUsd` (default 10 USD) - or when the next call could
take it past the cap (the dearest call so far is the guess) - no more calls
are made: the Summary falls back to TED's description and the go/no-go
waits for next month. A call that times out or reports no cost counts as
the dearest call so far (at least 0.25 USD). On a Claude subscription the figure is the CLI's estimate, not a
bill.

**Award report.** Once a week - the first daily run on or after
`leadsAT.awardsDay` (default monday; off: never) - leadsAT makes the draft
`Summary awards for AT YYYY-MM-DD`: the top 25 winners of Austrian IT
tenders (same CPV codes) in the last 12 months, by number of wins, with
their total value in EUR, typical buyers and last win, and two CSVs (top
winners, every award). TED's result notices are searched afresh; national
results are the ones the daily runs collected (kept 400 days in
`~/.boring-stuff/leadsAT-awards.json`), so they fill up over the first
year. A TED notice with several winners counts a win for each but its
value for none (TED doesn't say how it is split); placeholder names such
as "Rahmenvereinbarungspartner 1" are left out.

Each day, once set up:

    boring-setup leadsAT             (--uninstall removes it)

It registers the Windows scheduled task `BoringStuffLeadsAT`, which runs
daily at `leadsAT.time` (default 08:00) while you're logged on, and also on
logon and unlock, so a day the PC was off is caught up. One draft a day,
never before `leadsAT.time`, and the award report once a week; a failed
run is tried again at the next logon or unlock. Messages - also which
national sources were skipped - go to `~/.boring-stuff/leadsAT.log`.

#### LeadsSK
New public IT tenders in Slovakia (focus: Bratislava) from TED and from
the national Vestník verejného obstarávania, as their own Outlook
**draft** `Summary leads for SK YYYY-MM-DD` with `leads-SK-YYYY-MM-DD.csv`
attached (issues #168, #169) - never merged with the Austrian one, never
sent. It is leadsAT's code for another country:

    leadsSK                 (search and make the draft now)
    leadsSK --lookback 30   (search the last 30 days instead of leadsSK.lookbackDays)
    leadsSK --dry-run       (print the list - no draft, nothing remembered)
    leadsSK --no-summary    (no Claude calls)
    leadsSK --awards        (the award report now; with --dry-run printed only)
    leadsSK --status        (the settings and the daily task)

The search is `leadsSK.query` - by default the Slovak buyers' and the
work performed in Slovakia - OR'ed with the same CPV codes performed in
Bratislava (NUTS SK01), which the draft and the CSV's `Bratislava` column
mark. Titles and descriptions are in English when TED has them, else in
Slovak; the default `leadsSK.keywords` mix English and Slovak words
(softvér, vývoj, údržba, dáta, umelá inteligencia, ...).

**National notices.** TED has only above-threshold tenders. The smaller
ones (*bežný postup*) are only in ÚVO's Vestník verejného obstarávania,
which ÚVO publishes as open data (CC BY 4.0) on data.slovensko.sk, one
JSON file per issue. leadsSK asks the catalogue which issues it published
in the lookback window, reads each issue once (what it held for
`leadsSK.cpv` is kept in `~/.boring-stuff/leadsSK-vestnik-cache.json`),
and adds its below-threshold calls for tenders (forms PF-SUTAZ-1) to the
draft with the source `SK-national` and a link to the notice on
uvo.gov.sk. Above-threshold notices are on TED as well, so they come from
TED; a national call with the title and buyer of a TED notice is shown
once, and a correction of a drafted notice doesn't come back.
An issue that can't be read is logged and skipped, and read again next
run; without the catalogue the TED draft is made all the same.
`leadsSK.sources` (default `ted national`) chooses the sources.

The catalogue gets an issue 0-7 days (about 3) after ÚVO publishes it,
and national calls often give only 11-13 days to bid: a call whose
deadline has passed by then is left out (the log counts them). Low-value
contracts (*zákazky s nízkou hodnotou*) are not in the Vestník at all.

**Award report.** Once a week - the first daily run on or after
`leadsSK.awardsDay` (default monday; off: never) - leadsSK makes the
draft `Summary awards for SK YYYY-MM-DD`: the top 25 winners of Slovak IT
contracts of the last 12 months, as for AT - TED's results plus the
Vestník's (above- and below-threshold), which the daily runs keep in
`~/.boring-stuff/leadsSK-awards.json`. A contract on both counts once;
"Alanata a. s." and "Alanata, a.s." are one winner. The Central Register
of Contracts (crz.gov.sk) isn't read: it has no CPV codes.

Its own settings (`leadsSK.query`, `.cpv`, `.keywords`, `.recipients`,
`.lookbackDays`, `.emptyDraft`, `.sources`, `.awardsDay`, `.time`), state
(`~/.boring-stuff/leadsSK-seen.json`), log (`leadsSK.log`) and daily task:

    boring-setup leadsSK             (the task BoringStuffLeadsSK, default 08:05)

The Claude summary, the go/no-go and its skills matrix work as in
leadsAT, with leadsAT's settings (`leadsAT.model`, `.goNoGoScore`,
`.skillsFile`); the monthly AI cost cap `leadsAT.aiMonthlyCapUsd` counts
the calls of both commands together.

#### LeadsESA
Open ESA tenders and calls for proposals (space and space business) from
esa-star Publication - ESA doesn't publish on TED - as their own Outlook
**draft** `Summary leads for ESA YYYY-MM-DD` with `leads-ESA-YYYY-MM-DD.csv`
attached (issue #170). Never merged with the AT or SK draft, never sent.

    leadsESA                (read the list and make the draft now)
    leadsESA --dry-run      (print the list - no draft, nothing remembered)
    leadsESA --no-summary   (no Claude calls)
    leadsESA --status       (the settings and the daily task)

It reads esa-star's public list (issued open competitions and calls for
proposals) without a login and keeps the items:

- whose closing date is still ahead (not cancelled),
- open to one of `leadsESA.countries` (default `AT, SK`); an item without a
  country list - the calls for proposals have none - is kept and marked
  "not stated",
- with at least `leadsESA.minScore` (default 1) of `leadsESA.keywords` in
  the title or description - ESA has no CPV codes. The default keywords
  leave out words that mean something else in space projects (front-end,
  architecture).

The draft and the CSV give the title, type, deadline, eligible countries,
score, summary and link, by score and then deadline. An item already
drafted (by its TA number) is left out
(`~/.boring-stuff/leadsESA-seen.json`).

The list comes from the JSON interface esa-star's own page loads. It isn't
documented and can change: an answer in another shape, or no answer, is
logged with a clear message and makes no draft. The tender documents need
an esa-star login, so the Claude summary and the go/no-go (as in leadsAT,
with leadsAT's model, score, skills matrix and the shared monthly AI cost
cap) use the public description only. esa-star's terms allow its content
for taking part in ESA tenders, not for publishing or passing it on - keep
the drafts within the team.

Its own settings (`leadsESA.keywords`, `.countries`, `.minScore`,
`.recipients`, `.emptyDraft`, `.time`), log (`leadsESA.log`) and daily task:

    boring-setup leadsESA            (the task BoringStuffLeadsESA, default 08:10)

#### Mp4to3
Extract mp3 audio from an .mp4 file, or every .mp4 file already sitting in
a folder (doesn't download anything itself - see `yt -a` for downloading +
extracting in one step), into a sibling `<name> - audio` folder.

Run command:

    mp4to3 [file.mp4]   (extract just that one file's audio)
    mp4to3 [folder]     (extract audio from every .mp4 file in the folder)

Also available from the File Explorer right-click menu on `.mp4` files
(see "Add Boring Stuff to the File Explorer right-click menu" above).

#### Yt
Download a YouTube video (or playlist) into `~/.boring-stuff/output`. Every
download gets its own subfolder there, named after its title.

Run command:

    yt [youtube url]                    (video only)
    yt -a [youtube url]                 (also extracts an mp3 into <content-folder>/audio/)
    yt -p [youtube playlist url]        (explicitly allow playlist download)
    yt -ten -tsk [youtube url]          (also download English + Slovak transcripts; -t is repeatable)
    yt -c [youtube url]                 (also move the content folder to the cloud after downloading)

Parameters:

**-a** - also extract an mp3 into `<content-folder>/audio/` (video stays in `<content-folder>`)

**-p** - explicitly allow playlist download

**-t\<langcode\>** - download a transcript in that language, alongside the video (repeatable, e.g. `-ten -tsk`); a language that isn't available is reported but doesn't stop the rest of the download

**-c** - move the content folder to `<cloud.folder>/<cloud.output>` after a successful download

Configuration (in `~/.boring-stuff/BoringStuff.yml`, only prompted for when
`-c` is used) - same `cloud.folder`/`cloud.output` config as `move-to`'s
`-o` flag:

    cloud:
      folder: G:\My Drive\boring-stuff
      output: output

#### Splitfiles
Split a large file into shorter parts, dispatching on file type -
`.mp4` (via ffmpeg's segment muxer, stream copy, no re-encoding) and
`.pdf` (via `pypdf`, by page count). Counterpart of `joinfiles`, above -
running `joinfiles` on the parts folder puts them back together.

Run command:

    splitfiles [file.mp4]         prompt for the part length, then split
    splitfiles [file.mp4] -m 45   split into 45-minute parts, no prompt
    splitfiles [file.pdf]         prompt for the pages per part, then split
    splitfiles [file.pdf] -p 20   split into 20-page parts, no prompt

`-m` only applies to videos and `-p` only to PDFs - the wrong one is
refused with a message.

For video, cut points are computed from the file's real duration
(`ffprobe`) up front: a part is only started for a remainder of at least
5 minutes - a shorter remainder is folded into the previous part instead
of becoming its own tiny file. PDFs follow the same idea: a remainder
under 1/6 of the part size is folded into the last part (21 pages in
10-page parts -> 10 + 11, not 10 + 10 + 1). A file that would end up as a
single part is reported as "nothing to split" and nothing is written. A
password-protected PDF is refused with a message.

Parts go into a sibling `<name> - parts\` folder, named
`<name> - part 01.mp4`, `<name> - part 02.mp4`, ... (`.pdf` likewise) -
the original file is never modified, moved, or deleted.

Also available from the File Explorer right-click menu on `.mp4` and
`.pdf` files (see "Add Boring Stuff to the File Explorer right-click menu"
above).

Configuration (in `~/.boring-stuff/BoringStuff.yml`) - optional
preferences: a missing key just falls back to
30 minutes / 10 pages rather than being prompted for:

    splitfiles:
      minutes: 30
      pdf_pages_per_part: 10

### cases/wins

#### Clipsave
Save clipboard content to your Downloads folder. Auto-detects the content
type - no prompt, no flags needed:

- image -> `<timestamp>.png`
- text -> `<timestamp>.txt`
- a copied file -> `<timestamp> <original name>` (copied, original left in place)
- a copied folder -> `<timestamp> <folder name>.zip`
- multiple copied files/folders -> each one handled per the rules above

Run command:

    clipsave

Timestamp format is `YYYY-MM-dd HH-mm-ss` (e.g. `2026-08-28 09-45-50`).
Prints a message and exits non-zero if the clipboard is empty or nothing
could be saved.

#### Background
Set your desktop background to a random picture from a configured folder, or
to a solid color. A color name is first tried against a standard 12-color
palette (red, orange, yellow, green, cyan, blue, purple, pink, brown, black,
white, gray); if that doesn't match, it falls back to CSS3/X11 color names
(e.g. `light blue`, `steelblue`), so most everyday color names work.

Run command:

    background
    background green
    background light blue

Configuration (in `~/.boring-stuff/BoringStuff.yml`), only needed for the
random-picture form:

    wallpaper:
      directory: C:\Pictures\Wallpapers

#### Daterename
Prefix files with their date, keeping the original name, so files from
different sources sort chronologically:

    IMG_4821.jpg  ->  2026-09-26_14-05-33_IMG_4821.jpg

Run command:

    daterename <file|folder>             date = file modification time (default)
    daterename --created <file|folder>   date = file creation time
    daterename --exif <file|folder>      date = when the photo was taken (EXIF)
    daterename --sent <file|folder>      date = when the e-mail was sent (.msg)
    daterename --dry-run ...             print "old -> new", rename nothing

On a folder, every file directly in it is renamed (not recursively;
`desktop.ini` / `Thumbs.db` are left alone). Modification time is the
default because Windows resets the creation time when a file is copied.
With `--exif`, files without an EXIF capture date (screenshots, PNGs,
non-images, and HEIC - Pillow can't read it) fall back to the modification
time; the summary says how many. With `--sent`, only the `.msg` files of a
folder are renamed; an e-mail without a sent date (a draft) or one that
can't be read keeps its name and is listed. `--created`, `--exif` and
`--sent` can't be combined.

Files already starting with a date prefix are skipped, so running it twice
never double-prefixes. A taken name gets a `(1)`, `(2)`, ... suffix -
nothing is overwritten. Exits non-zero if any rename failed.

Also in the File Explorer right-click menu: "Rename with date" on every
file and folder, "Rename with photo date (EXIF)" on folders and
`.jpg`/`.jpeg`/`.heic`/`.tif`/`.tiff` files, "Rename with date (sent)" on
folders and `.msg` files.

Optional configuration (in `~/.boring-stuff/BoringStuff.yml`):

    daterename:
      format: "%Y-%m-%d_%H-%M-%S"

#### Email-extract
Create PDF files from the attachments of `.msg` e-mails.

Run command:

    email-extract <file.msg|folder>   create the PDFs next to the e-mails
    email-extract                     process the e-mails in the drop folder

**On a file or a folder** (issue #188) - also in the File Explorer
right-click menu, as "Extract email" on `.msg` files and on folders:

- Every PDF attachment is saved as `<.msg name>_<attachment name>.pdf`:
  `Invoice.msg` with `A.pdf` and `B.pdf` gives `Invoice_A.pdf` and
  `Invoice_B.pdf`. A very long name is shortened.
- The image attachments of one e-mail (pictures in the signature too) are
  combined into `<.msg name>_images.pdf`.
- The `.msg` files are not moved, renamed or changed. Links in the e-mail
  are not downloaded, and other attachments (Word, Excel, ...) are ignored.
- On a folder, every `.msg` directly in it is processed (not recursively).
- Running it again creates no duplicates: a PDF that is already there is
  left alone, and a different one with the same name gets a `(1)`, `(2)`,
  ... suffix. Nothing is overwritten.
- One bad e-mail doesn't stop the rest. The summary lists e-mails without a
  usable attachment and those that failed; a failure gives a non-zero exit.

The PDFs are named after the `.msg`, so to have the sent date in their names,
run `daterename --sent` first.

**Without an argument**, it processes the drop folder: drag an e-mail from
Outlook (right-click has no supported context-menu option, and dropping onto
a taskbar icon or a shortcut is refused - dropping into empty space in a real
Explorer folder window is the trigger that actually works) into the
configured drop folder, then run this command to extract from each one:

- a PDF attachment - saved into the output folder
- image attachments - each saved into the output folder, and also combined
  into a single PDF
- a link to a `.pdf` in the email body - downloaded into the output folder
  after you agree, if it leads to a public address, really is a PDF, and
  takes at most 50 MB and 60 seconds

Opening a link can tell the sender when, and from which IP address, you did.
So for each e-mail with such links the command lists them and asks once;
Enter means no, and without a console nothing is downloaded. The setting
`outlook.pdfLinks` changes that: `ask` (the default), `on` (download without
asking) or `off` (never). One e-mail gets at most 10 downloads and 120
seconds for all of them; links that are skipped are listed, so you can open
them yourself.

Every output file is named `<yyyy-mm-dd> <sender name>[.ext]` (date = the
email's sent date, sender = its display name); content already saved
under that name is detected by a hash check and reused instead of being
duplicated, and any remaining name collision gets a `(1)`, `(2)`, ...
suffix, same as `clipsave`. Processed `.msg` files are moved into a
`processed` subfolder of the drop folder (not deleted), renamed to
`<yyyy-mm-dd processed> <sender name> <yyyy-mm-dd sent> <subject>.msg`. Long
subjects and sender names are shortened. An e-mail that can't be moved (it is
open in Outlook, say) is reported and stays for the next run.

The output starts with the full paths of the drop, output and processed
folders, shows where each processed `.msg` ended up, and ends with the output
folder's full path - so you know where to look without remembering
`~/.boring-stuff`.

Also available from the taskbar Jump List (see the taskbar setup section
above) once `boring-setup taskbar` has been (re-)run.

Configuration (in `~/.boring-stuff/BoringStuff.yml`) - prompted for and
saved automatically on first run if missing:

    outlook:
      dropFolderName: emails-to-process
      pdfLinks: ask        (optional, never prompted for: ask, on or off)

The drop folder (`~/.boring-stuff/<dropFolderName>`) and the output folder
(`~/.boring-stuff/output`) are created automatically if they don't exist.

#### Epubconvert
Convert an EPUB book to PDF and Markdown, next to the book:
`Kniha.epub` -> `Kniha.pdf` and `Kniha.md`. See issue #143.

Run command:

    epubconvert <book.epub> [...]     both files
    epubconvert --pdf <book.epub>     only the PDF
    epubconvert --md <book.epub>      only the Markdown

- The PDF is A4, with calibre's default font size, and its chapters become
  bookmarks.
- The Markdown is text only, without images. It is handy for searching,
  or for giving to Claude.
- The book is never touched, and an existing `.pdf` or `.md` is never
  overwritten: the new one gets a `(1)`, `(2)`, ... suffix.
- A book that fails prints calibre's last lines, and the other books are
  still converted. A book with DRM can't be converted.

It uses calibre's `ebook-convert`: from `PATH`, else from
`C:\Program Files\Calibre2`. The new-computer setup installs calibre; on
its own:

    winget install calibre.calibre

Also available from the File Explorer right-click menu on `.epub` files,
as "Convert to PDF and Markdown" (see "Add Boring Stuff to the File
Explorer right-click menu" above). Re-run `boring-setup explorer-menu` to
add it.

#### Makezip
Zip a folder and everything in it into a timestamped archive, saved next to
the folder (in its parent directory) - a quick dated snapshot before you
change something.

Run command:

    makezip [folder]   zip that folder
    makezip            zip the current working directory

The archive is named `<folder>_yyyy_mm_dd___HH_mm_ss.zip` (24-hour local
time, three underscores between date and time), e.g. zipping
`C:\Work\Report` creates `C:\Work\Report_2026_09_26___14_05_33.zip`. The
folder itself is the zip's top-level entry, so extracting gives back a
`Report\...` folder. Everything inside is included - no exclusions (`.git`,
`node_modules`, ... are zipped too). The folder is never modified; an
existing zip of the same name is never overwritten (a `(1)`, `(2)`, ...
suffix is added). Prints the created archive's path and size.

A path that doesn't exist, a file, or a drive root (no parent to write
into) prints a message and exits non-zero.

Also available from the File Explorer right-click menu on folders, as
"Make a zip version" (see "Add Boring Stuff to the File Explorer
right-click menu" above).

#### Move-to
Move a file or folder to a cloud-synced destination - `-s` for the shared
folder, `-o` for the output folder. `cloud.folder` is a plain local path
(e.g. a Google Drive for Desktop mount) - no Google API/OAuth involved;
whatever sync client is watching that path picks up the move on its own.
A name collision at the destination gets a `(1)`, `(2)`, ... suffix, same
as `clipsave`.

Run command:

    move-to -s <file-or-folder>    move to <cloud.folder>/<cloud.share>
    move-to -o <file-or-folder>    move to <cloud.folder>/<cloud.output>

Also available from the File Explorer right-click menu, on both files and
folders (see "Add Boring Stuff to the File Explorer right-click menu"
above).

Configuration (in `~/.boring-stuff/BoringStuff.yml`) - prompted for and
saved automatically on first run if missing. `cloud.folder` has no
default (a real external path); `cloud.share`/`cloud.output` default to
`share`/`output`:

    cloud:
      folder: G:\.shortcut-targets-by-id\<id>\Dodo\boring-stuff
      share: share
      output: output



