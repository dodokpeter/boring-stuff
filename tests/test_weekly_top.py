from datetime import date, datetime

import pytest

pytest.importorskip("win32com.shell.shell")

from cases.devs.taskbar import weekly_top  # noqa: E402

MONDAY = date(2026, 12, 14)  # the run; last week is 7 - 13 December


def week_of_runs(counts, day=date(2026, 12, 9)):
    """usage entries: {command: runs} on `day`."""
    return [
        (command, datetime(day.year, day.month, day.day, 10)) for command, runs in counts.items() for _ in range(runs)
    ]


def everything_installed(_command):
    return True


BUSY = {"json-pretty": 20, "clipsave": 15, "makezip": 10, "stats": 4, "yt": 2}  # 51 runs, 5 commands


def test_last_week_is_the_calendar_week_before():
    assert weekly_top.last_week(MONDAY) == (date(2026, 12, 7), date(2026, 12, 13))
    assert weekly_top.last_week(date(2026, 12, 16)) == (date(2026, 12, 7), date(2026, 12, 13))


def test_a_busy_week_gives_its_top_three():
    top = weekly_top.weekly_top(week_of_runs(BUSY), MONDAY, everything_installed)

    assert top == ["json-pretty", "clipsave", "makezip"]


def test_fifty_runs_are_not_enough():
    quiet = {**BUSY, "yt": 1}  # 50 runs

    assert weekly_top.weekly_top(week_of_runs(quiet), MONDAY, everything_installed) is None


def test_three_commands_are_not_enough():
    three = {"json-pretty": 30, "clipsave": 20, "makezip": 10}

    assert weekly_top.weekly_top(week_of_runs(three), MONDAY, everything_installed) is None


def test_only_last_week_counts():
    this_week = week_of_runs(BUSY, day=MONDAY)
    week_before = week_of_runs(BUSY, day=date(2026, 12, 6))

    assert weekly_top.weekly_top(this_week + week_before, MONDAY, everything_installed) is None


def test_a_command_no_longer_installed_is_skipped():
    top = weekly_top.weekly_top(week_of_runs(BUSY), MONDAY, lambda command: command != "clipsave")

    assert top == ["json-pretty", "makezip", "stats"]


def test_the_top_is_saved_and_read_back():
    assert weekly_top.saved_top() == []

    weekly_top.save_top(date(2026, 12, 7), ["a", "b", "c"])

    assert weekly_top.saved_top() == ["a", "b", "c"]


def test_a_damaged_saved_top_is_none():
    weekly_top.state_path().parent.mkdir(parents=True, exist_ok=True)
    weekly_top.state_path().write_text("{not json", encoding="utf-8")

    assert weekly_top.saved_top() == []


def test_refresh_rebuilds_the_list_after_a_busy_week():
    rebuilt, messages = [], []

    top = weekly_top.refresh(MONDAY, week_of_runs(BUSY), rebuild=lambda: rebuilt.append(True), log=messages.append)

    assert top and rebuilt == [True]
    assert weekly_top.saved_top() == top
    assert "now ends with" in messages[0]


def test_refresh_leaves_the_list_after_a_quiet_week():
    weekly_top.save_top(date(2026, 11, 30), ["a", "b", "c"])
    rebuilt, messages = [], []

    top = weekly_top.refresh(
        MONDAY, week_of_runs({"stats": 3}), rebuild=lambda: rebuilt.append(True), log=messages.append
    )

    assert top is None and rebuilt == []
    assert weekly_top.saved_top() == ["a", "b", "c"]
    assert "stays as it is" in messages[0]


def test_the_task_runs_every_monday_when_available():
    xml = weekly_top.task_xml(today=date(2026, 12, 10))

    assert "<StartBoundary>2026-12-10T06:00:00</StartBoundary>" in xml
    assert "<Monday />" in xml and "<WeeksInterval>1</WeeksInterval>" in xml
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in xml
    assert "pythonw.exe" in xml and 'weekly_top.py" --run' in xml


class Schtasks:
    def __init__(self, exists):
        self.exists, self.calls = exists, []

    def __call__(self, *args):
        self.calls.append(args)

        class Result:
            returncode = 0 if self.exists or args[0] != "/Query" else 1
            stdout = stderr = ""

        return Result()


def test_install_and_remove_the_task(monkeypatch):
    fake = Schtasks(exists=True)
    monkeypatch.setattr(weekly_top, "schtasks", fake)

    weekly_top.install_task()
    assert fake.calls[0][:3] == ("/Create", "/TN", weekly_top.TASK_NAME)
    assert weekly_top.remove_task() is True
    assert fake.calls[-1][:3] == ("/Delete", "/TN", weekly_top.TASK_NAME)


def test_removing_a_missing_task_does_nothing(monkeypatch):
    fake = Schtasks(exists=False)
    monkeypatch.setattr(weekly_top, "schtasks", fake)

    assert weekly_top.remove_task() is False
    assert not any(call[0] == "/Delete" for call in fake.calls)


def test_the_scheduled_run_logs_to_a_file(monkeypatch):
    monkeypatch.setattr(weekly_top, "refresh", lambda log: log("Week x: stays as it is."))

    weekly_top.main(["--run"])

    assert "stays as it is" in (weekly_top.config_directory() / weekly_top.LOG_NAME).read_text(encoding="utf-8")
