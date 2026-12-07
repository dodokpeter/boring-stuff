# Global hotkeys through AutoHotkey v2 (issue #109): the generated script,
# the checks before it's written, and setting it up / removing it - with the
# Startup shortcut, AutoHotkey and the running process faked.

from pathlib import Path

import pytest

from cases.devs.hotkeys import setup_hotkeys
from core.wrappers import command_path


def write_config(home, text):
    folder = home / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")


@pytest.fixture
def system(monkeypatch, tmp_path):
    """Fakes for everything outside ~/.boring-stuff: the Startup shortcut,
    AutoHotkey and its process."""
    calls = []
    monkeypatch.setattr(setup_hotkeys, "STARTUP_DIR", tmp_path / "Startup")

    def create_shortcut(target, arguments=""):
        calls.append(("shortcut", str(target), arguments))
        setup_hotkeys.shortcut_path().parent.mkdir(parents=True, exist_ok=True)
        setup_hotkeys.shortcut_path().write_text("lnk", encoding="utf-8")

    monkeypatch.setattr(setup_hotkeys, "create_shortcut", create_shortcut)
    monkeypatch.setattr(setup_hotkeys, "stop_running_script", lambda: calls.append(("stop",)))
    monkeypatch.setattr(setup_hotkeys, "autohotkey_exe", lambda: None)
    monkeypatch.setattr(setup_hotkeys.subprocess, "Popen", lambda args, cwd: calls.append(("start", *args)))
    monkeypatch.setattr(setup_hotkeys, "missing_commands", lambda names: [])
    return calls


# --- the script ---


def test_a_console_command_runs_hidden_without_input():
    line = setup_hotkeys.run_line("clipsave", "^!s", windowed=False)

    exe = command_path("clipsave")
    assert line == (f"^!s::Run(A_ComSpec ' /c \"\"{exe}\" <nul\"', '{Path.home()}', 'Hide')  ; clipsave - Ctrl+Alt+S")


def test_a_windowed_command_is_started_as_it_is():
    line = setup_hotkeys.run_line("boring-admin", "^!a", windowed=True)

    assert line == f"^!a::Run('\"{command_path('boring-admin')}\"', '{Path.home()}')  ; boring-admin - Ctrl+Alt+A"


def test_quotes_and_backticks_are_escaped_in_ahk_strings():
    assert setup_hotkeys.ahk_string("it's `x`") == "'it`'s ``x``'"


def test_the_script_has_a_header_and_one_line_per_hotkey():
    script = setup_hotkeys.render_script({"clipsave": "^!s", "boring-admin": "^!a"}, windowed={"boring-admin"})

    lines = script.split("\r\n")
    assert "#Requires AutoHotkey v2.0" in lines
    assert "#SingleInstance Force" in lines
    assert lines[-1] == ""
    hotkey_lines = [line for line in lines if "::" in line]
    assert [line.split("::")[0] for line in hotkey_lines] == ["^!s", "^!a"]
    assert "'Hide'" in hotkey_lines[0] and "'Hide'" not in hotkey_lines[1]


def test_boring_admin_is_a_windowed_command():
    assert "boring-admin" in setup_hotkeys.windowed_commands()
    assert "clipsave" not in setup_hotkeys.windowed_commands()


# --- checks ---


def test_valid_hotkeys_have_no_problems(monkeypatch):
    monkeypatch.setattr(setup_hotkeys, "missing_commands", lambda names: [])

    assert setup_hotkeys.problems({"clipsave": "^!s", "b64d": "^!d"}) == []


@pytest.mark.parametrize(
    ("hotkeys", "message"),
    [
        ({"no-such-command": "^!s"}, "'no-such-command' is not a Boring Stuff command"),
        ({"clipsave": "Ctrl+Alt+S"}, "is not a hotkey"),
        ({"clipsave": "^!s", "b64d": "^!s"}, "Ctrl+Alt+S is used twice"),
    ],
)
def test_invalid_hotkeys_are_refused(hotkeys, message):
    assert message in setup_hotkeys.problems(hotkeys)[0]


def test_a_switched_off_command_is_refused(tmp_path, monkeypatch):
    write_config(tmp_path, "policy:\n  disabled:\n  - b64d\n")
    monkeypatch.setattr(setup_hotkeys, "missing_commands", lambda names: [])

    assert setup_hotkeys.problems({"clipsave": "^!s", "b64d": "^!d"}) == [
        "Switched off on this device: b64d - remove their hotkeys."
    ]


def test_a_command_that_is_not_installed_is_refused(monkeypatch):
    monkeypatch.setattr(setup_hotkeys, "missing_commands", lambda names: ["clipsave"])

    assert "Not installed: clipsave" in setup_hotkeys.problems({"clipsave": "^!s"})[0]


# --- setting up and removing ---


def test_setup_writes_the_script_and_the_startup_shortcut(tmp_path, system, capsys):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')

    setup_hotkeys.main([])

    script = setup_hotkeys.script_path()
    assert script == tmp_path / ".boring-stuff" / "boring-stuff.ahk"
    assert "^!s::Run(" in script.read_text(encoding="utf-8-sig")
    assert ("shortcut", str(script), "") in system
    out = capsys.readouterr().out
    assert "Ctrl+Alt+S  clipsave" in out
    assert "AutoHotkey v2 is not installed" in out


def test_with_autohotkey_the_shortcut_runs_it_and_the_script_starts_now(tmp_path, system, monkeypatch, capsys):
    exe = tmp_path / "AutoHotkey64.exe"
    monkeypatch.setattr(setup_hotkeys, "autohotkey_exe", lambda: exe)
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')

    setup_hotkeys.main([])

    script = setup_hotkeys.script_path()
    assert ("shortcut", str(exe), f'"{script}"') in system
    assert ("start", str(exe), str(script)) in system
    assert "The hotkeys work now." in capsys.readouterr().out


def test_invalid_hotkeys_stop_the_setup(tmp_path, system, capsys):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n  b64d: "^!s"\n')

    with pytest.raises(SystemExit) as stopped:
        setup_hotkeys.main([])

    assert stopped.value.code == 1
    assert "used twice" in capsys.readouterr().out
    assert not setup_hotkeys.script_path().exists()
    assert system == []


def test_without_hotkeys_the_old_ones_are_removed(tmp_path, system, capsys):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')
    setup_hotkeys.main([])
    write_config(tmp_path, "app: boring-stuff\n")

    setup_hotkeys.main([])

    assert not setup_hotkeys.script_path().exists()
    assert not setup_hotkeys.shortcut_path().exists()
    assert ("stop",) in system
    assert "No hotkeys in BoringStuff.yml" in capsys.readouterr().out


def test_uninstall_stops_and_removes_everything(tmp_path, system, capsys):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')
    setup_hotkeys.main([])

    setup_hotkeys.main(["--uninstall"])

    assert not setup_hotkeys.script_path().exists()
    assert not setup_hotkeys.shortcut_path().exists()
    assert system[-1] == ("stop",)
    assert "Removed the hotkeys." in capsys.readouterr().out


# --- finding AutoHotkey ---


def test_autohotkey_is_found_in_program_files(tmp_path, monkeypatch):
    exe = tmp_path / "AutoHotkey" / "v2" / "AutoHotkey64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nothing"))
    monkeypatch.setitem(__import__("sys").modules, "winreg", None)  # no registry entry

    assert setup_hotkeys.autohotkey_exe() == exe


def test_no_autohotkey(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setitem(__import__("sys").modules, "winreg", None)

    assert setup_hotkeys.autohotkey_exe() is None
