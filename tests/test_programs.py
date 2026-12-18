# core/programs.py: programs are started by their full path, never found in
# the current folder (Windows searches it first for a bare name).

import re
from pathlib import Path

import pytest

from core import programs
from core.programs import ProgramNotFound, find_program, program_file_name, require_program, system_program

ROOT = Path(__file__).resolve().parent.parent


def make_program(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"")
    path.chmod(0o755)
    return path


def test_a_program_on_path_is_found_by_its_full_path(tmp_path, monkeypatch):
    program = make_program(tmp_path / "bin", program_file_name("tool"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_program("tool") == str(program)
    assert require_program("tool") == str(program)


def test_the_first_path_folder_wins(tmp_path, monkeypatch):
    first = make_program(tmp_path / "a", program_file_name("tool"))
    make_program(tmp_path / "b", program_file_name("tool"))
    monkeypatch.setenv("PATH", f"{tmp_path / 'a'}{programs.os.pathsep}{tmp_path / 'b'}")
    assert find_program("tool") == str(first)


@pytest.mark.parametrize("path_entry", ["", ".", "CWD"])
def test_the_current_folder_is_never_searched(tmp_path, monkeypatch, path_entry):
    monkeypatch.chdir(tmp_path)
    make_program(tmp_path, program_file_name("tool"))
    monkeypatch.setenv("PATH", str(tmp_path) if path_entry == "CWD" else path_entry)
    assert find_program("tool") is None


@pytest.mark.skipif(not programs.WINDOWS, reason="only Windows runs .bat and .cmd by name")
@pytest.mark.parametrize("planted", ["tool.bat", "tool.cmd", "tool.com", "tool"])
def test_on_windows_only_the_exe_counts(tmp_path, monkeypatch, planted):
    make_program(tmp_path / "bin", planted)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_program("tool") is None


def test_a_missing_program_says_how_to_install_it(monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ProgramNotFound, match="tool was not found on PATH - winget install tool"):
        require_program("tool", "winget install tool")
    with pytest.raises(FileNotFoundError):  # what a bare-name run raised before
        require_program("tool")


def test_windows_programs_come_from_system32(monkeypatch):
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    assert system_program("schtasks") == str(Path(r"C:\Windows") / "System32" / "schtasks.exe")


SOURCES = [p for folder in ("cases", "core") for p in (ROOT / folder).rglob("*.py")]
BARE_NAME = re.compile(r'\[\s*"(git|schtasks|ffmpeg|ffprobe|claude|ping|ebook-convert|powershell|cmd)"|shutil\.which\(')


@pytest.mark.parametrize("source", SOURCES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_program_is_started_by_its_bare_name(source):
    text = source.read_text(encoding="utf-8")
    assert not BARE_NAME.search(text), "start programs with core.programs, not by name"
    assert re.search(r"^\s*\"?ping ", text, re.M) is None
