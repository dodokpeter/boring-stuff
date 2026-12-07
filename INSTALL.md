# How to install Boring Stuff

Windows 10 or 11 only. Boring Stuff is installed from a **git clone**, not
from PyPI and not with `uv tool install` - see [Why a git clone](#why-a-git-clone)
at the end.

## 1. Install the tools it needs

In PowerShell:

```powershell
winget install Git.Git
winget install astral-sh.uv
```

Close and reopen the terminal afterwards, so `git` and `uv` are on `PATH`.
You don't need to install Python: `uv` downloads Python 3.12 by itself (the
project is pinned to 3.12, see the README).

Optional, only for the commands that use them:

| Install | Needed by |
| :--- | :--- |
| `winget install ffmpeg` | `yt` (MP3), `mp4to3`, `splitfiles` / `joinfiles` on videos |
| `winget install denoland.deno` | `yt` - YouTube needs a JavaScript runtime |
| [Claude Code](https://claude.com/claude-code) (`claude`), signed in | `summarizator` |
| Google Drive for Desktop (or OneDrive) | `cloud.folder`: `move-to`, `shared-drive`, `yt -c`, `batch`, `config-backup` |

## 2. Clone and install

Pick a folder that will stay where it is: the taskbar Jump List, the
Explorer menu and the scheduled `batch` task store absolute paths into it.
If you move the folder later, re-run the setup scripts in step 4.

```powershell
git clone https://github.com/dodokpeter/boring-stuff.git C:\Projects\boring-stuff
```

```powershell
cd C:\Projects\boring-stuff
```

```powershell
uv sync
```

`uv sync` creates `.venv` and installs every command as a `.exe` in
`.venv\Scripts` (`yt.exe`, `stats.exe`, `boring-admin.exe`, ...).

```powershell
./setup.ps1
```

`setup.ps1` creates `~\.boring-stuff` and adds a `boring` function to your
PowerShell profile. Run `boring` in a new terminal to activate the
environment.

## 3. Make the commands available in every terminal

Pick one:

- **Activate when needed:** run `boring` in a terminal (from `setup.ps1`),
  then type commands directly: `stats`, `yt <url>`, ...
- **Without activating:** `uv run <command>` from the repo folder.
- **Always on PATH:** add `.venv\Scripts` to your user `PATH` once, then
  open a new terminal:

  ```powershell
  [Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path", "User") + ";C:\Projects\boring-stuff\.venv\Scripts", "User")
  ```

  This also puts the project's `python.exe` on `PATH`, after any Python
  already there. If you use Python for other work, prefer `boring`.

Check it works:

```powershell
hello
```

## 4. Optional: Windows integration

Each of these is opt-in, and each has `--uninstall`.

| What | Command |
| :--- | :--- |
| Taskbar icon with a Jump List (Boring admin, b64d, ...) | `uv run python cases/devs/taskbar/setup_taskbar_icon.py` |
| **Boring** submenu in the Explorer right-click menu | `uv run python cases/devs/explorer_menu/setup_explorer_menu.py` |
| Daily run of the `batch` queue | `batch-schedule` |

## 5. Settings

The first time a command needs a setting, it asks for it and saves the
answer to `~\.boring-stuff\BoringStuff.yml`. To see and edit all settings
in one window, run `boring-admin` (or use the Jump List).

**Setting up another computer?** Set `cloud.folder` (any command that uses
it asks), then restore the settings from the old computer:

```powershell
config-backup --restore --from OLD-PC-NAME
```

`config-backup --list` shows which computers have backups. See
[cases/README.md](cases/README.md#config-backup).

## Upgrading

```powershell
git pull
```

```powershell
uv sync
```

Then read [CHANGELOG.md](CHANGELOG.md):

- Anything under **Breaking** - a renamed or removed command, or changed
  behaviour - may need a change on your side.
- If an entry says so, re-run the taskbar or Explorer menu setup from step 4.

## Uninstalling

1. Remove the Windows integration, if you installed it:

   ```powershell
   uv run python cases/devs/taskbar/setup_taskbar_icon.py --uninstall
   ```

   ```powershell
   uv run python cases/devs/explorer_menu/setup_explorer_menu.py --uninstall
   ```

   ```powershell
   batch-schedule --uninstall
   ```

   Windows can't un-pin a taskbar icon from a script: if it's still pinned,
   right-click it and choose **Unpin from taskbar**.
2. Remove the `# BoringStuff: activate shortcut` block from your PowerShell
   profile (`notepad $PROFILE`), and `.venv\Scripts` from `PATH` if you
   added it.
3. Delete the repo folder.
4. Your settings in `~\.boring-stuff` are kept on purpose. To remove them
   too - back them up first with `config-backup` if you may want them
   again:

   ```powershell
   Remove-Item -Recurse -Force $HOME\.boring-stuff
   ```

## Why a git clone

`uv tool install git+https://github.com/dodokpeter/boring-stuff` is the
usual way to install a Python command-line tool. It was tried for this
project (issue #111). The commands themselves install and run, but these
parts break, because they need files that aren't Python modules and so
aren't in the installed package:

- the taskbar Jump List and the Explorer menu start `.bat` wrappers kept
  beside their setup scripts, which point at `.venv\Scripts`;
- `summarizator` needs the agent definition in `.claude/agents/`;
- the setup scripts themselves (taskbar, Explorer menu) have no command of
  their own.

Fixing that means packaging those files and moving the wrappers and
shortcuts to the tool's paths. That is a lot of change for a project that
is also developed from the same clone, so the clone stays the one
supported install. It also makes upgrading simple: `git pull` and
`uv sync`.
