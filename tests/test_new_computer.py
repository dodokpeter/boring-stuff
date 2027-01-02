import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cases.devs.boring_setup import TARGETS

SETUP = Path(__file__).resolve().parent.parent / "setup"
SCRIPT = SETUP / "new-computer.ps1"
PACKAGES = SETUP / "winget-packages.json"


def package_ids():
    data = json.loads(PACKAGES.read_text(encoding="utf-8"))
    return [package["PackageIdentifier"] for source in data["Sources"] for package in source["Packages"]]


def test_winget_list_is_a_winget_export():
    data = json.loads(PACKAGES.read_text(encoding="utf-8"))
    assert data["$schema"] == "https://aka.ms/winget-packages.schema.2.0.json"
    assert data["Sources"][0]["SourceDetails"]["Name"] == "winget"
    ids = package_ids()
    assert len(ids) == len(set(ids))
    assert {"Git.Git", "astral-sh.uv"} <= set(ids)


def test_integrations_match_boring_setup_targets():
    text = SCRIPT.read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith("$known = @("))
    names = {name.strip().strip('"') for name in line.split("(", 1)[1].rsplit(")", 1)[0].split(",")}
    assert names == set(TARGETS) | {"batch"}


def test_script_is_ascii():
    # Windows PowerShell 5.1 reads a file without a BOM as the ANSI code page.
    SCRIPT.read_text(encoding="ascii")


windows_only = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("powershell") is None, reason="needs Windows PowerShell"
)


@pytest.fixture
def fake_repo(tmp_path):
    """A copy of the script in a repo whose setup.ps1 and uv only log what
    they were asked to do: nothing real is touched."""
    repo = tmp_path / "repo"
    (repo / "setup").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "setup")
    shutil.copy(PACKAGES, repo / "setup")
    log = tmp_path / "calls.log"
    (repo / "setup.ps1").write_text(f'Add-Content -Path "{log}" -Value "setup.ps1"\n', encoding="ascii")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv.cmd").write_text(
        f'@echo off\r\necho uv %*>>"{log}"\r\nif "%3"=="%FAIL_ON%" exit /b 3\r\nexit /b 0\r\n', encoding="ascii"
    )
    return repo, bin_dir, log


def run_script(fake_repo, *args, fail_on=""):
    repo, bin_dir, log = fake_repo
    env = {**os.environ, "FAIL_ON": fail_on or "-none-"}
    env["PATH"] = f"{bin_dir};{env['PATH']}"
    script = str(repo / "setup" / "new-computer.ps1").replace("'", "''")  # a ' in the user's folder
    command = f"& '{script}' -SkipPrograms {' '.join(args)}; exit $LASTEXITCODE"
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


@windows_only
def test_runs_the_steps_in_order(fake_repo):
    result, calls = run_script(fake_repo, "-RestoreFrom", "OLD-PC", "-Integrations", "taskbar,vocab,batch")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [call.strip() for call in calls] == [
        "setup.ps1",
        "uv run config-backup --restore --from OLD-PC",
        "uv run boring-setup taskbar",
        "uv run boring-setup vocab",
        "uv run batch-schedule",
    ]


@windows_only
def test_dry_run_runs_nothing(fake_repo):
    result, calls = run_script(fake_repo, "-DryRun", "-RestoreFrom", "OLD-PC")
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == []
    assert "uv run boring-setup explorer-menu" in result.stdout


@windows_only
def test_a_failed_integration_goes_on_but_fails_the_run(fake_repo):
    result, calls = run_script(fake_repo, "-Integrations", "taskbar,explorer-menu", fail_on="taskbar")
    assert result.returncode == 1
    assert calls[-1].strip() == "uv run boring-setup explorer-menu"
    assert "these steps failed: Windows integration: taskbar" in result.stdout


@windows_only
def test_a_failed_restore_stops(fake_repo):
    result, calls = run_script(fake_repo, "-RestoreFrom", "OLD-PC", fail_on="--restore")
    assert result.returncode == 1
    assert [call.strip() for call in calls] == ["setup.ps1", "uv run config-backup --restore --from OLD-PC"]


@windows_only
def test_integrations_as_one_comma_string_through_file(fake_repo):
    # How the documented powershell -File command passes them.
    repo, bin_dir, log = fake_repo
    env = {**os.environ, "FAIL_ON": "-none-", "PATH": f"{bin_dir};{os.environ['PATH']}"}
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo / "setup" / "new-computer.ps1"),
            "-SkipPrograms",
            "-Integrations",
            "taskbar,vocab",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    calls = [call.strip() for call in log.read_text().splitlines()]
    assert calls == ["setup.ps1", "uv run boring-setup taskbar", "uv run boring-setup vocab"]


@windows_only
def test_an_unknown_integration_stops_before_anything_runs(fake_repo):
    result, calls = run_script(fake_repo, "-Integrations", "taskbar,nonsense")
    assert result.returncode == 2
    assert "Unknown -Integrations: nonsense" in result.stdout
    assert calls == []


@windows_only
def test_addons_are_added_before_the_integrations(fake_repo):
    result, calls = run_script(fake_repo, "-Addons", "https://example.com/a.git,x.git", "-Integrations", "mine")

    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == [
        "setup.ps1",
        "uv run boring-addon add https://example.com/a.git",
        "uv run boring-addon add x.git",
        "uv run boring-setup mine",
    ]


@windows_only
def test_an_integration_of_an_addon_that_is_already_there(fake_repo):
    (fake_repo[0] / "addons" / "my-scripts").mkdir(parents=True)

    result, calls = run_script(fake_repo, "-Integrations", "mine")

    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == ["setup.ps1", "uv run boring-setup mine"]
