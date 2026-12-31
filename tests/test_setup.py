import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "setup.ps1"
SHELLS = [shell for shell in ("powershell", "pwsh") if shutil.which(shell)]
MARKER = "# BoringStuff: activate shortcut"


@pytest.fixture(params=SHELLS)
def run_setup(request, tmp_path):
    """Run the real script with a disposable home, profile and stand-in for uv."""
    repo = tmp_path / "Peter's $clone"
    repo.mkdir()
    shutil.copy(SCRIPT, repo)
    (repo / "BoringStuff.yml").write_text("defaults: true\n", encoding="ascii")
    command = """
        Set-Variable HOME $env:TEST_HOME -Force -ErrorAction Stop
        $PROFILE = Join-Path $HOME 'profile.ps1'
        function uv {
            if ($args -join ' ' -eq 'run --no-sync boring-addon sync') {
                Set-Content -LiteralPath "$HOME/addons.log" -Value $PWD.Path -Encoding utf8
                $global:LASTEXITCODE = [int]$env:ADDONS_RESULT
                return
            }
            if ($args -join ' ' -ne 'sync') { throw 'Expected uv sync' }
            Set-Content -LiteralPath "$HOME/uv.log" -Value $PWD.Path -Encoding utf8
            # Like the real uv: a program that reports its progress on stderr.
            & $env:TEST_PYTHON -c "import sys; sys.stderr.write('Resolved packages')"
            $global:LASTEXITCODE = [int]$env:UV_RESULT
        }
        if ($env:TEST_MODE -eq 'no uv') { Remove-Item Function:uv; $env:PATH = '' }
        if ($env:TEST_MODE -eq 'redirected') { & "$env:TEST_REPO/setup.ps1" *> "$HOME/setup.log" }
        else { & "$env:TEST_REPO/setup.ps1" }
        if ($PWD.Path -ne $HOME) { throw 'Changed the calling directory' }
        exit $LASTEXITCODE
    """

    def run(code=0, mode="", addons=0):
        result = subprocess.run(
            [request.param, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
            env={
                **os.environ,
                "TEST_HOME": str(tmp_path),
                "TEST_REPO": str(repo),
                "TEST_PYTHON": sys.executable,
                "TEST_MODE": mode,
                "UV_RESULT": str(code),
                "ADDONS_RESULT": str(addons),
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
        )
        assert result.returncode == code, result.stdout + result.stderr
        return result.stdout

    return repo, run


def test_failed_sync_stops_before_setup(run_setup, tmp_path):
    _, run = run_setup
    assert "Setup complete!" not in run(code=17)
    assert not (tmp_path / ".boring-stuff").exists()
    assert not (tmp_path / "profile.ps1").exists()


def test_setup_from_another_directory(run_setup, tmp_path):
    repo, run = run_setup
    run()
    assert Path((tmp_path / "uv.log").read_text(encoding="utf-8-sig").strip()) == repo
    assert (tmp_path / ".boring-stuff" / "BoringStuff.yml").read_bytes() == (repo / "BoringStuff.yml").read_bytes()
    profile = (tmp_path / "profile.ps1").read_text(encoding="utf-8-sig")
    assert profile.count(MARKER) == 1
    path = str(repo / ".venv" / "Scripts" / "Activate.ps1").replace("'", "''")
    assert f"    & '{path}'" in profile


def test_refresh_old_shortcut_without_changing_surrounding_profile(run_setup, tmp_path):
    repo, run = run_setup
    profile = tmp_path / "profile.ps1"
    before = "# užívateľ\r\n"
    after = "\r\nfunction other { 'keep me' }\r\n"
    old = (
        f"{MARKER}\r\nfunction boring {{\r\n"
        "    param([Parameter(ValueFromRemainingArguments = $true)] $IgnoredArgs)\r\n"
        '    & "C:\\old\\.venv\\Scripts\\Activate.ps1"\r\n}'
    )
    profile.write_bytes((before + old + after).encode("utf-8-sig"))
    run()
    updated = profile.read_bytes()
    assert updated.startswith(before.encode("utf-8-sig"))
    assert updated.endswith(after.encode())
    text = updated.decode("utf-8-sig")
    assert text.count(MARKER) == 1
    assert "C:\\old" not in text
    path = str(repo / ".venv" / "Scripts" / "Activate.ps1").replace("'", "''")
    assert f"    & '{path}'" in text
    run()
    assert profile.read_bytes() == updated


def test_customized_shortcut_is_left_alone(run_setup, tmp_path):
    _, run = run_setup
    profile = tmp_path / "profile.ps1"
    custom = f"{MARKER}\nfunction boring {{ 'my version' }}\n".encode()
    profile.write_bytes(custom)
    run()
    assert profile.read_bytes() == custom


def test_missing_uv_stops_before_setup(run_setup, tmp_path):
    _, run = run_setup
    output = run(code=1, mode="no uv")
    assert "uv is not installed" in output
    assert "Setup complete!" not in output
    assert not (tmp_path / ".boring-stuff").exists()
    assert not (tmp_path / "profile.ps1").exists()


def test_redirected_output_does_not_stop_a_successful_setup(run_setup, tmp_path):
    # Windows PowerShell 5.1 turns redirected stderr lines into error records.
    _, run = run_setup
    run(mode="redirected")
    assert MARKER in (tmp_path / "profile.ps1").read_text(encoding="utf-8-sig")


def test_failed_sync_is_still_noticed_with_redirected_output(run_setup, tmp_path):
    _, run = run_setup
    run(code=17, mode="redirected")
    assert not (tmp_path / "profile.ps1").exists()


def test_profile_that_is_not_utf8_is_left_alone(run_setup, tmp_path):
    _, run = run_setup
    profile = tmp_path / "profile.ps1"
    ansi = "# používateľ\r\n".encode("cp1250")
    profile.write_bytes(ansi)
    output = run()
    assert "notsavedasUTF-8" in "".join(output.split())  # the console wraps the warning anywhere
    assert "Setup complete!" in output
    assert profile.read_bytes() == ansi


def test_empty_profile_gets_a_bom(run_setup, tmp_path):
    # Without one, Windows PowerShell 5.1 misreads a clone path with letters like ľ.
    _, run = run_setup
    profile = tmp_path / "profile.ps1"
    profile.touch()
    run()
    assert profile.read_bytes().startswith(b"\xef\xbb\xbf")
    assert MARKER in profile.read_text(encoding="utf-8-sig")


@pytest.mark.parametrize("addons", [0, 1])
def test_addons_are_installed_again_after_the_sync(run_setup, tmp_path, addons):
    # uv sync removes them; one that fails doesn't stop the setup (issue #190).
    repo, run = run_setup
    (repo / "addons" / "my-scripts").mkdir(parents=True)
    output = run(addons=addons)
    assert (tmp_path / "addons.log").exists()
    assert ("Not every addon could be installed" in output) == bool(addons)
    assert "Setup complete!" in output


def test_without_addons_nothing_is_said_about_them(run_setup, tmp_path):
    _, run = run_setup
    assert "Installing addons" not in run()
    assert not (tmp_path / "addons.log").exists()
