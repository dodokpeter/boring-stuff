# Global hotkeys through AutoHotkey v2 (issue #109): the generated script,
# the checks before it's written, and setting it up / removing it - with the
# Startup shortcut, AutoHotkey and the running process faked.

import sys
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
    monkeypatch.setattr(setup_hotkeys, "taken_hotkeys", lambda hotkeys: {})
    monkeypatch.setattr(setup_hotkeys, "refresh_menus", lambda: calls.append(("refresh",)) or [])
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
    assert system[-2:] == [("stop",), ("refresh",)]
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


# --- hotkeys another program already uses (issue #118) ---


@pytest.mark.parametrize(
    ("hotkey", "expected"),
    [
        ("^!s", (0x2 | 0x1, ord("S"))),
        ("#+F5", (0x8 | 0x4, 0x74)),
        ("^!0", (0x3, ord("0"))),
        ("^Numpad1", (0x2, 0x61)),
        ("^!Esc", (0x3, 0x1B)),
        ("^!PgDn", (0x3, 0x22)),
    ],
)
def test_a_hotkey_is_turned_into_windows_flags_and_a_key_code(hotkey, expected):
    assert setup_hotkeys.windows_hotkey(hotkey) == expected


def test_every_named_key_has_a_key_code():
    from core.configuration.settings import HOTKEY_NAMED_KEYS

    assert HOTKEY_NAMED_KEYS <= set(setup_hotkeys.VIRTUAL_KEYS)


def test_only_taken_hotkeys_are_reported(monkeypatch):
    monkeypatch.setattr(setup_hotkeys, "hotkey_taken", lambda flags, key: key == ord("D"))

    assert setup_hotkeys.taken_hotkeys({"clipsave": "^!s", "b64d": "^!d"}) == {"b64d": "^!d"}


def test_a_taken_hotkey_is_a_warning_and_the_rest_is_set_up(tmp_path, system, monkeypatch, capsys):
    monkeypatch.setattr(setup_hotkeys, "taken_hotkeys", lambda hotkeys: {"b64d": "^!d"})
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n  b64d: "^!d"\n')

    setup_hotkeys.main([])

    out = capsys.readouterr().out
    assert "Warning: Ctrl+Alt+D (b64d) is already used by Windows or another program" in out
    assert "Ctrl+Alt+S" not in out.split("Warning")[1]
    script = setup_hotkeys.script_path().read_text(encoding="utf-8-sig")
    assert "^!s::" in script and "^!d::" in script


def test_our_own_running_script_is_stopped_before_the_check(tmp_path, system, monkeypatch):
    monkeypatch.setattr(setup_hotkeys, "taken_hotkeys", lambda hotkeys: system.append(("check",)) or {})
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')

    setup_hotkeys.main([])

    assert system.index(("stop",)) < system.index(("check",))


@pytest.mark.skipif(sys.platform != "win32", reason="RegisterHotKey is Windows only")
def test_a_really_registered_hotkey_is_found():
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    flags, key = setup_hotkeys.windows_hotkey("^!+F24")  # nobody uses Ctrl+Alt+Shift+F24
    assert not setup_hotkeys.hotkey_taken(flags, key)
    assert user32.RegisterHotKey(None, 1, flags, key)
    try:
        assert setup_hotkeys.hotkey_taken(flags, key)
    finally:
        user32.UnregisterHotKey(None, 1)
    assert not setup_hotkeys.hotkey_taken(flags, key)


# --- the hotkeys shown in the menus (issue #112) ---


def test_setup_refreshes_the_menus_after_writing_the_script(tmp_path, system, monkeypatch, capsys):
    monkeypatch.setattr(
        setup_hotkeys,
        "refresh_menus",
        lambda: system.append(("refresh", setup_hotkeys.script_path().exists())) or ["the Explorer menu"],
    )
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')

    setup_hotkeys.main([])

    assert ("refresh", True) in system
    assert "Updated the hotkeys shown in the Explorer menu." in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["--uninstall"], []])
def test_removing_the_hotkeys_refreshes_the_menus_after_removing_the_script(tmp_path, system, monkeypatch, argv):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')
    setup_hotkeys.main([])
    if not argv:
        write_config(tmp_path, "app: boring-stuff\n")
    monkeypatch.setattr(
        setup_hotkeys, "refresh_menus", lambda: system.append(("refresh", setup_hotkeys.script_path().exists())) or []
    )

    setup_hotkeys.main(argv)

    assert system[-1] == ("refresh", False)


@pytest.mark.skipif(sys.platform != "win32", reason="the menus are Windows only")
def test_refresh_menus_refreshes_only_what_is_set_up(monkeypatch, tmp_path):
    from cases.devs.explorer_menu import setup_explorer_menu
    from cases.devs.taskbar import setup_taskbar_icon

    calls = []
    monkeypatch.setattr(setup_explorer_menu, "is_registered", lambda: True)
    monkeypatch.setattr(setup_explorer_menu, "register_all", lambda: calls.append("explorer"))
    monkeypatch.setattr(setup_taskbar_icon, "SHORTCUT_PATH", tmp_path / "Boring.lnk")
    monkeypatch.setattr(setup_taskbar_icon, "register_jump_list", lambda: calls.append("jump list"))

    assert setup_hotkeys.refresh_menus() == ["the Explorer menu"]
    assert calls == ["explorer"]

    (tmp_path / "Boring.lnk").write_text("lnk", encoding="utf-8")
    monkeypatch.setattr(setup_explorer_menu, "is_registered", lambda: False)

    assert setup_hotkeys.refresh_menus() == ["the taskbar Jump List"]
