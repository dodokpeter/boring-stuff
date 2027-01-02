# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Boring Stuff is a personal collection of small Windows automation commands
(`clipsave`, `qr`, `translate`, `leadsAT`, ...). It runs on Windows only, but
CI also runs the tests on Linux. The repository is public.

The workflow rules (branch and PR for every change, changelog, real-state
check-ins) are in the `boring-stuff-conventions` skill,
`.claude/skills/boring-stuff-conventions/SKILL.md`. Load it before changing
anything here.

## Commands

```powershell
uv sync                                                   # install; also (re)creates the command .exe files
uv run pytest tests/ -q                                   # all tests
uv run pytest tests/test_policy.py -q                     # one file
uv run pytest tests/test_policy.py::test_everything_is_allowed_without_a_config
uv run ruff check .
uv run ruff format .                                      # CI runs it with --check
```

- Python is pinned to 3.12: `quickjs` has no prebuilt Windows wheels for
  newer versions.
- `uv sync` replaces the `.exe` files in `.venv\Scripts`, and fails while one
  of them is running (an open `translate` or `boring-admin` window).
- CI (`.github/workflows/tests.yml`) runs `lint`, and `test` on Ubuntu and
  Windows.

## Architecture

`cases/` holds the commands, grouped by topic; `core/` holds what they share.
There are no `__init__.py` files (namespace packages). A new non-Python file
that a command needs at run time must be listed in
`[tool.setuptools.package-data]`, or a `uv tool install` leaves it out.

### What every command does

A command is an entry in `pyproject.toml`: `[project.scripts]`, or
`[project.gui-scripts]` for a windowed app with no console. Its `main()`
starts with:

```python
ensure_allowed("name")  # core/policy.py: stops if switched off in policy.disabled
record_usage("name")  # core/stats.py: ~/.boring-stuff/usage.jsonl
```

`tests/test_policy.py` checks that every command calls `ensure_allowed` with
its own name. The comment block at the top of the module is user-facing: Boring
admin shows its first sentence as the command's description.

### Settings

`~/.boring-stuff/BoringStuff.yml` is the only config file, with one exception:
the skills matrix for the leads go/no-go rating, `~/.boring-stuff/leadsAT-skills.yml`
or the path in `leadsAT.skillsFile` (`cases/webs/leads_at_gonogo.py`).
`core/configuration/settings.py` is the registry of every key: type, default,
description and check. Commands take defaults and checks from it, and Boring
admin builds its window from it. A test fails when a command reads a key that
isn't registered. `default=None` means required: `load_config_value()` in
`user_conf.py` asks for it on first use and saves the answer. The file is
written with ruamel.yaml in round-trip mode, so pass the object from
`load_config()` back to `save_config()` to keep the user's comments.

Other state (picks, caches, logs, "seen" files) also lives in
`~/.boring-stuff/`. Use `write_atomically()` for files that are replaced.

### Addons

`boring-addon` (`cases/devs/boring_addon.py`) installs commands from other
repositories, cloned into `addons/`. `core/addons.py` loads what they add, and
only when it is needed: an addon must never break or slow down another command.
So don't use `SETTINGS`, the `boring-stuff` distribution or `TARGETS` where
addons count too, but `all_settings()`, `policy.installed_commands()` and
`load_addons().setup_targets()`. A plain `uv sync` uninstalls addons;
`boring-addon sync` puts them back.

### Ways a command gets started

Besides a terminal, a command can be started by:

- the taskbar Jump List (`cases/devs/taskbar`) and the Explorer menu
  (`cases/devs/explorer_menu`), through `.bat` launchers that
  `core/wrappers.py` writes to `~/.boring-stuff/wrappers/`
- a global hotkey (`cases/devs/hotkeys`, AutoHotkey): hidden, with no input
- a daily Windows scheduled task running `pythonw`: `sys.stdout` and
  `sys.stderr` are `None`
- the `batch` queue

`boring-setup <target>` installs these, except the nightly `batch` run, which
`batch-schedule` registers. Run it again after a command they use is added or
renamed. They point at the install that ran the
setup, never at the repo, so they work from a clone and after `uv tool install`.

Text-to-text commands (`b64d`, `qr`, `json-pretty`) are also registered in
`core/text_actions.py`, which the Text actions palette runs in-process.

### Security boundaries

- Start other programs by full path with `find_program`, `require_program` or
  `system_program` (`core/programs.py`), never by bare name: Windows looks in
  the current folder first, which is often a downloaded or synced one.
- The `batch` queue file is in a cloud-synced folder, so its content is
  untrusted. Only commands in `QUEUEABLE` run, and commands use
  `inside_batch()` (`core/batch_guard.py`) to accept less.
- Addresses found in notices or web pages are fetched only with `public_get()`
  (`cases/webs/leads_at_national.py`), which refuses this PC and the local
  network, also after a redirect. It also checks the address it connected to,
  through `checked_get()`, so callers must not pass it plain `requests.get`.

### Claude calls

Commands use the user's Claude Code login, not an API key: they run
`claude -p` with `--tools ""` and `--strict-mcp-config`, from
`~/.boring-stuff`, with the untrusted text on stdin. There are three callers:
`cases/vocab/translator.py`, `cases/devs/summarizator.py` and
`cases/webs/leads_at_ai.py`. The last one adds a monthly cost cap shared by all
leads commands.

### Leads commands (`cases/webs/leads_*.py`)

`leads_at.py` holds the shared code for leadsAT and leadsSK. A `Country` object
(`AT`, `SK`) carries what differs, and its code gives the setting prefix, state
file names and task name; `leads_sk.py` only calls it. `leads_esa.py` reads
another source but reuses the same parts. Around them:

- `leads_at_national.py` with `leads_at_eforms.py` (Austria) and
  `leads_sk_vestnik.py` (Slovakia): national notices
- `leads_at_summary.py`, `leads_at_gonogo.py`: the Claude parts
- `leads_at_awards.py`: the weekly report of winners
- `leads_at_schedule.py`: the daily tasks

They only save Outlook drafts and never send. If a TED results page can't be
fetched, no draft is made and nothing is remembered; a national source that
fails is logged and skipped. `--dry-run` makes no draft and remembers nothing.

### GUI

The windows use customtkinter. Logic goes in a separate module without Tk
(`model.py` in `boring_admin` and `text_actions`), so it is tested without a
display.

## Tests

For every test, `tests/conftest.py` points the home folder at `tmp_path` and
fakes the DNS lookup of the leads commands (`leads_at_national.resolve`).
Nothing else is blocked, so each test has to mock its own calls: tests must not
reach the real Claude, network, clipboard or Outlook.
Guard Windows-only modules with `pytest.importorskip("winreg")` or similar.
