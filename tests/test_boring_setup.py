# boring-setup (issue #115): runs the taskbar, the Explorer menu or the hotkeys setup.

import sys

import pytest

from cases.devs import boring_setup


@pytest.fixture
def setups(monkeypatch):
    calls = []
    monkeypatch.setattr(boring_setup, "run_setup", lambda target, uninstall: calls.append((target, uninstall)))
    monkeypatch.setattr(boring_setup.sys, "platform", "win32")
    return calls


@pytest.mark.parametrize("target", ["taskbar", "explorer-menu", "hotkeys"])
def test_runs_the_setup(setups, target):
    boring_setup.main([target])

    assert setups == [(target, False)]


def test_uninstall(setups):
    boring_setup.main(["explorer-menu", "--uninstall"])

    assert setups == [("explorer-menu", True)]


def test_an_unknown_target_is_an_error(setups):
    with pytest.raises(SystemExit) as stopped:
        boring_setup.main(["desktop"])

    assert stopped.value.code == 2
    assert setups == []


def test_windows_only(setups, monkeypatch, capsys):
    monkeypatch.setattr(boring_setup.sys, "platform", "linux")

    with pytest.raises(SystemExit) as stopped:
        boring_setup.main(["taskbar"])

    assert stopped.value.code == 1
    assert setups == []
    assert "Windows only" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != "win32", reason="the setup scripts need Windows")
def test_run_setup_passes_uninstall_to_the_setup_script(monkeypatch):
    from cases.devs.taskbar import setup_taskbar_icon

    calls = []
    monkeypatch.setattr(setup_taskbar_icon, "main", lambda argv: calls.append(argv))

    boring_setup.run_setup("taskbar", uninstall=True)

    assert calls == [["--uninstall"]]
