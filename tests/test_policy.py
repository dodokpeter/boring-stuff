# Switching commands off on this device (issue #103): policy.disabled in
# the config, ensure_allowed() in every command, and the guard that no
# command forgets it. Path.home() is a tmp_path here (tests/conftest.py).

import ast
import importlib.util
import json
from pathlib import Path

import pytest

from core import policy

REPO = Path(__file__).resolve().parent.parent


def write_config(home, text):
    directory = home / ".boring-stuff"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "BoringStuff.yml").write_text(text, encoding="utf-8")


def usage_lines(home):
    path = home / ".boring-stuff" / "usage.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# --- installed commands --------------------------------------------------------------


def test_installed_commands_lists_console_and_windowed_commands_but_not_noop():
    commands = policy.installed_commands()

    assert commands["yt"] == "cases.webs.yt:main"
    assert commands["boring-admin"] == "cases.gui.boring_admin.app:main"
    assert "noop" not in commands
    assert list(commands) == sorted(commands)


def test_command_description_is_the_first_sentence_of_the_module_comment():
    assert policy.command_description("cases.wins.clipsave:main") == (
        "Save clipboard content to a timestamped file/copy in your Downloads folder."
    )
    assert policy.command_description("no.such.module:main") == ""


# --- reading the policy --------------------------------------------------------------


def test_everything_is_allowed_without_a_config(isolated_usage_stats):
    assert policy.disabled_commands() == set()
    assert policy.is_allowed("yt")
    assert not (isolated_usage_stats / ".boring-stuff" / "BoringStuff.yml").exists()  # not created


def test_everything_is_allowed_without_a_policy_key(isolated_usage_stats):
    write_config(isolated_usage_stats, "summarizator:\n  maxParts: 3\n")

    assert policy.disabled_commands() == set()


def test_listed_commands_are_disabled(isolated_usage_stats):
    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - yt\n  - summarizator\n")

    assert policy.disabled_commands() == {"yt", "summarizator"}
    assert not policy.is_allowed("yt")
    assert policy.is_allowed("clipsave")


def test_boring_admin_can_never_be_disabled(isolated_usage_stats):
    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - boring-admin\n")

    assert policy.is_allowed("boring-admin")


@pytest.mark.parametrize("text", ["policy: [unclosed\n", "policy:\n  disabled: yt\n", "- just\n- a list\n"])
def test_an_unreadable_policy_disables_nothing(isolated_usage_stats, text):
    write_config(isolated_usage_stats, text)

    assert policy.disabled_commands() == set()


# --- ensure_allowed ------------------------------------------------------------------


def test_ensure_allowed_does_nothing_for_an_allowed_command(isolated_usage_stats):
    policy.ensure_allowed("yt")


def test_a_disabled_command_stops_with_a_message_and_exit_code_1(isolated_usage_stats, capsys):
    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - yt\n")

    with pytest.raises(SystemExit) as stopped:
        policy.ensure_allowed("yt")

    assert stopped.value.code == 1
    assert capsys.readouterr().err.strip() == "yt: not allowed to run on this device"


def test_a_disabled_windowed_app_shows_a_message_box(isolated_usage_stats, monkeypatch):
    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - some-window\n")
    shown = []
    monkeypatch.setattr(policy, "show_message_box", shown.append)

    with pytest.raises(SystemExit):
        policy.ensure_allowed("some-window", window=True)

    assert shown == ["some-window: not allowed to run on this device"]


def test_a_disabled_command_does_nothing_and_records_no_usage(isolated_usage_stats, monkeypatch, capsys):
    from cases.pictures import negative

    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - negative\n")
    monkeypatch.setattr(negative, "invert_one", lambda *a, **k: pytest.fail("a disabled command ran"))

    with pytest.raises(SystemExit) as stopped:
        negative.main(["anything"])

    assert stopped.value.code == 1
    assert "negative: not allowed to run on this device" in capsys.readouterr().err
    assert usage_lines(isolated_usage_stats) == []


def test_the_scheduled_batch_run_stops_when_batch_is_disabled(isolated_usage_stats, monkeypatch):
    pytest.importorskip("winreg")
    from cases.devs import batch_schedule

    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - batch\n")
    monkeypatch.setattr(batch_schedule, "process_queue_file", lambda *a: pytest.fail("the queue ran"))

    assert batch_schedule.run_scheduled() == 1


# --- guard: every command checks the policy first --------------------------------------


def calls_ensure_allowed(function, name):
    for node in ast.walk(function):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "ensure_allowed"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == name
        ):
            return True
    return False


def test_every_command_calls_ensure_allowed_with_its_own_name():
    problems = []
    for name, target in policy.installed_commands().items():
        module, function_name = target.split(":")
        source = Path(importlib.util.find_spec(module).origin).read_text(encoding="utf-8")
        functions = [
            node
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef) and node.name == function_name
        ]
        if not functions or not calls_ensure_allowed(functions[0], name):
            problems.append(f'{target} does not call ensure_allowed("{name}")')
    assert problems == []
