Automating the mundane to focus on what matters.

A collection of Python utility scripts for daily productivity.

**Windows only.** Several commands (`background`, the taskbar setup, `clipsave`)
depend on `pywin32` for Shell/registry integration and won't work on macOS or
Linux.

## ⚡ Install

See **[INSTALL.md](INSTALL.md)** - installing on a new PC (as a tool, or
from a git clone to work on it), the optional taskbar / Explorer menu /
scheduled batch, moving settings from another computer, upgrading and
uninstalling.

In short, to use the commands:

```powershell
winget install Git.Git
winget install astral-sh.uv
uv tool install git+https://github.com/dodokpeter/boring-stuff
uv tool update-shell
```

To work on Boring Stuff: `git clone` it, then `uv sync` and `./setup.ps1`
in the clone.

### New computer

From a git clone, one script installs the programs (`winget`), runs
`setup.ps1`, restores your settings from the old computer and sets up the
taskbar and Explorer menu. It is safe to run again, and `-DryRun` shows what
it would do:

```powershell
winget install Git.Git
git clone https://github.com/dodokpeter/boring-stuff.git C:\Projects\boring-stuff
cd C:\Projects\boring-stuff
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\new-computer.ps1 -DryRun -RestoreFrom OLD-PC-NAME
```

Windows doesn't run scripts until you allow them; `-ExecutionPolicy Bypass`
allows them for this one run only.

See [INSTALL.md](INSTALL.md#new-computer-in-one-step) for the options.

Upgrading: `uv tool upgrade boring-stuff` (or `git pull` and `uv sync` in
a clone), then check [CHANGELOG.md](CHANGELOG.md) for anything under
**Breaking**.

---

## 🔧 Environment & Dependencies

### Python Management
This project is pinned to **Python 3.12** (`.python-version`, and
`requires-python` in `pyproject.toml`) - not just "3.12+". `quickjs`'s
prebuilt Windows wheels only go up to 3.12; on a newer interpreter `uv`
would resolve past them and try to compile `quickjs` from source, which
fails without MSVC Build Tools installed. `uv sync`/`uv run` respect
`.python-version` automatically - if 3.12 isn't already on the machine,
`uv` downloads it itself (via `uv python install`), no manual Path edits
or Anaconda needed.
* **Virtual Environments:** Managed automatically via `uv` or `venv`.
* **Dependencies:** All core libraries are tracked in `pyproject.toml`, locked in `uv.lock`.

### Core Libraries Used:
| Library | Usage |
| :--- | :--- |
| `pyyaml` | Reads/writes `~/.boring-stuff/BoringStuff.yml` |
| `openpyxl` | Excel automation |
| `requests` | HTTP requests (`email-extract`) |
| `yt-dlp` | YouTube video/audio downloads |
| `quickjs` | JS runtime for yt-dlp's challenge-solving |
| `pillow` | Image processing (`negative`, `shrink`, `clipsave`, `background`, taskbar icon) |
| `pillow-heif` | Reads iPhone HEIC photos (`shrink`) |
| `pyperclip` | Clipboard read/write (`b64d`/`b64e`, `json-pretty`, `clipsave`) |
| `pywin32` | Windows-only Shell/taskbar Jump List integration, image clipboard (`qr`) |
| `segno` | QR codes (`qr`, Text actions) |
| `zxing-cpp` | Reads QR codes from images (`qrd`) |

---

## Additional installations

### epubconvert command

It converts EPUB books with calibre's `ebook-convert`. The new-computer
setup installs calibre; on its own:

```winget install calibre.calibre```

### yt command

For the MP3 extraction to work, ffmpeg must be on your system path.
The Modern Way: The easiest way to install it is via winget (Windows Package Manager):

```winget install ffmpeg```
After installing, restart your terminal. yt-dlp will automatically find it.

Path environment variable modified; restart your shell to use the new value.
Command line alias added: "ffmpeg"
Command line alias added: "ffplay"
Command line alias added: "ffprobe"

YouTube recently started requiring a JavaScript (JS) runtime to extract video information properly. 
Without it, you get that "Video not available" error even if the video is perfectly fine.
```winget install denoland.deno```

If you still get "Challenge solving failed"
If the logs say challenge solving failed even after the steps above, it's time to force the download directly into your script's environment. Use this command:
```uv run yt-dlp --remote-components ejs:github --update-base```


## 📖 Available Commands
Run `stats` in your terminal to verify the installation.

* [Command Reference](./cases/README.md) - Full list of available automation scripts.
* [CHANGELOG.md](CHANGELOG.md) - what changed, and what's Breaking.

## Versioning

There's no built release artifact yet (see [CHANGELOG.md](CHANGELOG.md) -
distribution is git-clone based for now), so a version tag is just a
label: it only ever gets created from a `master` commit whose CI (`lint`
and both `test` matrix legs) is green.



## 🛠️ Internal Maintenance Notes
<details>
<summary>Troubleshooting Pillow/DLL issues</summary>

If you encounter `ImportError: DLL load failed` for Pillow on Windows, ensure you are not mixing Conda and Pip environments. Using the `uv` setup above bypasses the old Anaconda 1.6.12 versioning conflicts.
</details>