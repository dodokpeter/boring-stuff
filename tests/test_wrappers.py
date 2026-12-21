# The .bat launchers of the taskbar Jump List and the Explorer menu
# (core/wrappers.py, issue #115). Home is a tmp_path (tests/conftest.py).

import sys
from pathlib import Path

from core import wrappers
from core.wrappers import Wrapper


def test_commands_are_looked_up_beside_the_running_python():
    expected = Path(sys.executable).parent / ("b64d.exe" if sys.platform == "win32" else "b64d")

    assert wrappers.command_path("b64d") == expected


def test_launchers_live_in_the_boring_stuff_folder(isolated_usage_stats):
    assert wrappers.wrapper_path("run_x.bat") == isolated_usage_stats / ".boring-stuff" / "wrappers" / "run_x.bat"


def test_a_launcher_runs_the_command_and_waits_before_closing(monkeypatch, tmp_path):
    monkeypatch.setattr(wrappers, "scripts_folder", lambda: tmp_path / "My Tools")
    exe = wrappers.command_path("move-to")

    text = wrappers.render(Wrapper("run_move.bat", "move-to", '-s "%~1"', title="move-to -s"))

    assert text.split("\r\n") == [
        "@echo off",
        "chcp 65001 >nul",
        "title Boring - move-to -s",
        f'"{exe}" -s "%~1"',
        "echo.",
        "echo Closing in 60 seconds...",
        r"%SystemRoot%\System32\PING.EXE -n 61 127.0.0.1 >nul",
        "",
    ]


def test_a_launcher_without_arguments_is_titled_by_its_command():
    text = wrappers.render(Wrapper("run_b64d.bat", "b64d"))

    assert "title Boring - b64d\r\n" in text
    assert f'"{wrappers.command_path("b64d")}"\r\n' in text


def test_a_handed_over_exit_code_closes_the_window_at_once():
    text = wrappers.render(Wrapper("run.bat", "summarizator", "%*", comments=("one", "two"), handed_over_exit_code=3))

    assert "rem one\r\nrem two\r\n" in text
    assert "if %errorlevel%==3 exit /b 0\r\necho." in text


def test_a_percent_sign_in_the_install_path_is_escaped(monkeypatch, tmp_path):
    monkeypatch.setattr(wrappers, "scripts_folder", lambda: tmp_path / "100%")

    text = wrappers.render(Wrapper("run.bat", "b64d"))

    assert "100%%" in text


def test_a_launcher_for_a_path_with_accents_is_written_in_utf8(monkeypatch, tmp_path, isolated_usage_stats):
    folder = tmp_path / "Ľubomír" / "Učenie"
    monkeypatch.setattr(wrappers, "scripts_folder", lambda: folder)

    [path] = wrappers.write_wrappers([Wrapper("run_b64d.bat", "b64d", title="b64d č")])

    data = path.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")  # no BOM: cmd.exe would try to run it
    text = data.decode("utf-8")
    assert text.startswith("@echo off\r\nchcp 65001 >nul\r\n")  # before the first non-ASCII line
    assert f'"{folder / ("b64d.exe" if sys.platform == "win32" else "b64d")}"' in text


def test_missing_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(wrappers, "scripts_folder", lambda: tmp_path)
    wrappers.command_path("b64d").write_text("", encoding="utf-8")

    assert wrappers.missing_commands(["b64d", "yt", "noop"]) == ["noop", "yt"]


def test_write_and_remove(isolated_usage_stats):
    mine = [Wrapper("run_a.bat", "b64d"), Wrapper("run_b.bat", "b64e")]
    other = [Wrapper("run_c.bat", "yt")]

    paths = wrappers.write_wrappers(mine + other)

    assert [path.name for path in paths] == ["run_a.bat", "run_b.bat", "run_c.bat"]
    assert all(path.is_file() for path in paths)

    wrappers.remove_wrappers(mine)
    assert sorted(path.name for path in wrappers.wrappers_folder().iterdir()) == ["run_c.bat"]

    wrappers.remove_wrappers(other)
    assert not wrappers.wrappers_folder().exists()


def test_remove_without_anything_written():
    wrappers.remove_wrappers([Wrapper("run_a.bat", "b64d")])
