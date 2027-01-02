# How to install Boring Stuff

Windows 10 or 11 only. There are two ways to install it, from the same
code:

- **As a tool** (`uv tool install`) - to use the commands. Nothing to keep
  in a folder of your own; upgrade with one command.
- **From a git clone** - to work on Boring Stuff itself: change a command,
  run the tests. You use the commands from the clone too.

Pick one per computer. Both put the same commands on `PATH`, and both keep
your settings in `~\.boring-stuff`.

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
| Google Drive for Desktop (or OneDrive) | `cloud.folder`: `move-to`, `yt -c`, `batch`, `config-backup` |

## 2a. Install as a tool

```powershell
uv tool install git+https://github.com/dodokpeter/boring-stuff
```

```powershell
uv tool update-shell
```

`uv tool install` puts every command (`yt.exe`, `stats.exe`,
`boring-admin.exe`, ...) into `~\.local\bin`; `uv tool update-shell` adds
that folder to your `PATH` once. Open a new terminal and check it works:

```powershell
stats
```

Continue with step 3.

## 2b. Install from a git clone

Pick a folder that will stay where it is: the taskbar Jump List, the
Explorer menu and the scheduled `batch` task point into it. If you move the
folder later, run `./setup.ps1` in the new folder to refresh the `boring`
shortcut, then repeat the integrations you chose in step 3.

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
`.venv\Scripts`.

```powershell
./setup.ps1
```

`setup.ps1` creates `~\.boring-stuff` and adds a `boring` function to your
PowerShell profile. Then make the commands available - pick one:

- **Activate when needed:** run `boring` in a new terminal, then type
  commands directly: `stats`, `yt <url>`, ...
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
stats
```

## 3. Optional: Windows integration

Each of these is opt-in, and each has `--uninstall`.

| What | Command |
| :--- | :--- |
| Taskbar icon with a Jump List (Boring admin, b64d, ...; every Monday it adds last week's most-used commands) | `boring-setup taskbar` |
| **Boring** submenu in the Explorer right-click menu | `boring-setup explorer-menu` |
| Global hotkeys from the `hotkeys` setting (needs AutoHotkey v2) | `boring-setup hotkeys` |
| Morning vocabulary emails (`vocab-digest`) | `boring-setup vocab` |
| Daily run of the `batch` queue | `batch-schedule` |

They point at the commands of the install that ran them. Run them again
after you move the clone, switch between a tool install and a clone, or
when [CHANGELOG.md](CHANGELOG.md) says so.

## 4. Settings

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

## New computer in one step

With a git clone, `setup\new-computer.ps1` does steps 1, 2b, 3 and 4 in
one go. Install Git and clone first (step 2b), then in the repo folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\new-computer.ps1 -DryRun -RestoreFrom OLD-PC-NAME
```

A new Windows computer doesn't run PowerShell scripts until you allow
them. `-ExecutionPolicy Bypass` allows this one run and changes nothing
for good (to allow your own scripts from now on instead:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`).

`-DryRun` only lists the steps. Without it, the script:

1. installs the programs in
   [setup/winget-packages.json](setup/winget-packages.json) with
   `winget import` - Git, uv, FFmpeg, Deno, AutoHotkey, Claude Code,
   Google Drive and calibre. Programs already installed are left as they
   are. winget asks you to accept the package agreements. Leave a program
   out by deleting its line, or skip the whole step with `-SkipPrograms`.
2. runs `setup.ps1` (`uv sync`, `~\.boring-stuff`, the `boring` function).
3. with `-Addons <repo address>`, adds those addons (`boring-addon add`,
   which asks before installing one).
4. with `-RestoreFrom OLD-PC-NAME`, restores that computer's settings with
   `config-backup --restore`. It asks for `cloud.folder` - so Google Drive
   must be signed in first - and before overwriting anything.
5. sets up the Windows integration: `-Integrations` takes any of
   `taskbar`, `explorer-menu`, `hotkeys`, `vocab` and `batch`
   (`batch-schedule`). The default is `taskbar,explorer-menu`.

Every step can be run again: it skips or refreshes what is already there.
A failed program or integration is reported at the end and the rest goes
on; a failed `setup.ps1` or restore stops the script. Signing in to Claude
Code (`claude`) and Google Drive stays manual.

## Upgrading

As a tool:

```powershell
uv tool upgrade boring-stuff
```

From a git clone, in the repo folder:

```powershell
git pull
```

```powershell
uv sync
```

If you use addons (`boring-addon`), `uv sync` has just uninstalled them; put
them back:

```powershell
uv run boring-addon sync
```

Then read [CHANGELOG.md](CHANGELOG.md):

- Anything under **Breaking** - a renamed or removed command, or changed
  behaviour - may need a change on your side.
- If an entry says so, re-run the setup from step 3.

## Uninstalling

1. Remove the Windows integration, if you installed it:

   ```powershell
   boring-setup taskbar --uninstall
   ```

   ```powershell
   boring-setup explorer-menu --uninstall
   ```

   ```powershell
   boring-setup hotkeys --uninstall
   ```

   ```powershell
   boring-setup vocab --uninstall
   ```

   ```powershell
   batch-schedule --uninstall
   ```

   Windows can't un-pin a taskbar icon from a script: if it's still pinned,
   right-click it and choose **Unpin from taskbar**.
2. Remove Boring Stuff itself:
   - as a tool: `uv tool uninstall boring-stuff`
   - from a git clone: remove the `# BoringStuff: activate shortcut` block
     from your PowerShell profile (`notepad $PROFILE`), `.venv\Scripts`
     from `PATH` if you added it, then delete the repo folder.
3. Your settings in `~\.boring-stuff` are kept on purpose. To remove them
   too - back them up first with `config-backup` if you may want them
   again:

   ```powershell
   Remove-Item -Recurse -Force $HOME\.boring-stuff
   ```
