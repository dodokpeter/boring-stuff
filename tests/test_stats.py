import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from core import stats


def test_usage_file_path_creates_boring_stuff_dir(tmp_path):
    path = stats.usage_file_path()

    assert path == tmp_path / ".boring-stuff" / "usage.jsonl"
    assert path.parent.is_dir()


def test_week_start_returns_monday_of_the_week():
    # 2026-08-31 is a Monday
    assert stats.week_start(datetime(2026, 9, 2)) == date(2026, 8, 31)


def test_week_start_accepts_a_date_directly():
    assert stats.week_start(date(2026, 9, 2)) == date(2026, 8, 31)


def test_week_start_on_a_monday_returns_itself():
    assert stats.week_start(datetime(2026, 8, 31)) == date(2026, 8, 31)


def test_record_usage_appends_an_entry():
    stats.record_usage("background")

    entries = stats.read_usage_entries()
    assert len(entries) == 1
    assert entries[0][0] == "background"


def test_record_usage_appends_multiple_calls():
    stats.record_usage("background")
    stats.record_usage("clipsave")
    stats.record_usage("background")

    entries = stats.read_usage_entries()
    assert [command for command, _ts in entries] == ["background", "clipsave", "background"]


def test_record_usage_never_raises_when_write_fails(monkeypatch):
    def raise_error(*args):
        raise OSError("disk full")

    monkeypatch.setattr(stats, "append_usage_entry", raise_error)
    monkeypatch.setattr(stats, "write_usage_entries", raise_error)

    stats.record_usage("background")  # must not raise


def test_record_usage_only_appends_while_nothing_is_old(monkeypatch):
    stats.write_usage_entries([("clipsave", datetime.now())])
    rewrites = []
    monkeypatch.setattr(stats, "write_usage_entries", lambda entries: rewrites.append(entries))

    stats.record_usage("background")

    assert rewrites == []  # one line added, the file not rewritten
    assert [command for command, _ts in stats.read_usage_entries()] == ["clipsave", "background"]


def test_a_lock_held_too_long_skips_the_entry_and_does_not_block(monkeypatch):
    monkeypatch.setattr(stats, "LOCK_SECONDS", 0.2)
    code = (
        "import sys, time; from pathlib import Path; from core import stats; "
        "Path.home = staticmethod(lambda: Path(sys.argv[1]))\n"
        "with stats.usage_lock():\n"
        "    Path(sys.argv[2]).touch(); time.sleep(30)"
    )
    held = Path.home() / "held"
    root = Path(__file__).resolve().parent.parent
    holder = subprocess.Popen([sys.executable, "-c", code, str(Path.home()), str(held)], cwd=root)
    try:
        deadline = time.monotonic() + 30
        while not held.exists():
            assert time.monotonic() < deadline and holder.poll() is None
            time.sleep(0.05)
        started = time.monotonic()

        stats.record_usage("background")  # must not raise or wait for the holder

        assert time.monotonic() - started < 5
        assert stats.read_usage_entries() == []
    finally:
        holder.kill()
        holder.wait()


def test_commands_started_at_once_each_keep_their_entry(tmp_path):
    go = tmp_path / "go"
    code = (
        "import sys, time; from pathlib import Path; from core import stats; "
        "Path.home = staticmethod(lambda: Path(sys.argv[1])); "
        "go = Path(sys.argv[2])\n"
        "while not go.exists(): time.sleep(0.005)\n"
        "for _ in range(50): stats.record_usage('photo')"
    )
    root = Path(__file__).resolve().parent.parent
    runs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(go)], cwd=root) for _ in range(8)]
    time.sleep(3)  # every process is up and waiting
    go.touch()
    assert all(run.wait(timeout=120) == 0 for run in runs)

    entries = (tmp_path / ".boring-stuff" / "usage.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(entries) == 400  # 8 commands x 50, none lost or half-written
    assert all(entry.endswith("}") for entry in entries)


def test_read_usage_entries_returns_empty_list_when_file_missing():
    assert stats.read_usage_entries() == []


def test_read_usage_entries_skips_malformed_lines():
    path = stats.usage_file_path()
    path.write_text(
        '{"command": "background", "timestamp": "2026-08-31T10:00:00"}\n'
        "not even json\n"
        '{"command": "clipsave"}\n'  # missing timestamp
        '{"timestamp": "2026-08-31T11:00:00"}\n'  # missing command
        "\n"
        '{"command": "clipsave", "timestamp": "not-a-date"}\n',
        encoding="utf-8",
    )

    entries = stats.read_usage_entries()
    assert [command for command, _ts in entries] == ["background"]


def test_write_usage_entries_round_trips_through_read(tmp_path):
    entries = [("background", datetime(2026, 8, 31, 10, 0, 0)), ("clipsave", datetime(2026, 8, 31, 11, 0, 0))]

    stats.write_usage_entries(entries)

    assert stats.read_usage_entries() == entries


def test_prune_old_entries_drops_entries_older_than_retention_window():
    now = datetime(2026, 9, 2)  # week of 2026-08-31
    too_old = datetime(2026, 8, 31) - stats.timedelta(weeks=stats.RETENTION_WEEKS)  # one week before the cutoff
    just_inside = stats.week_start(now) - stats.timedelta(weeks=stats.RETENTION_WEEKS - 1)

    entries = [
        ("old", too_old),
        ("kept", datetime.combine(just_inside, datetime.min.time())),
        ("current", now),
    ]

    pruned = stats.prune_old_entries(entries, now)

    assert [command for command, _ts in pruned] == ["kept", "current"]


def test_record_usage_prunes_old_entries_on_write(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 2)  # week of 2026-08-31

    monkeypatch.setattr(stats, "datetime", FixedDateTime)

    old_entry_time = FixedDateTime(2026, 1, 1)
    stats.write_usage_entries([("ancient", old_entry_time)])

    stats.record_usage("background")

    entries = stats.read_usage_entries()
    assert [command for command, _ts in entries] == ["background"]


def test_count_by_command():
    entries = [
        ("background", datetime(2026, 8, 31)),
        ("clipsave", datetime(2026, 8, 31)),
        ("background", datetime(2026, 8, 31)),
    ]

    assert stats.count_by_command(entries) == {"background": 2, "clipsave": 1}


def test_top_commands_sorts_by_count_desc_then_name_asc():
    entries = [
        ("clipsave", datetime(2026, 8, 31)),
        ("background", datetime(2026, 8, 31)),
        ("background", datetime(2026, 8, 31)),
        ("email-extract", datetime(2026, 8, 31)),
        ("clipsave", datetime(2026, 8, 31)),
    ]

    assert stats.top_commands(entries) == [("background", 2), ("clipsave", 2), ("email-extract", 1)]


def test_top_commands_respects_limit():
    entries = [("background", datetime(2026, 8, 31)), ("clipsave", datetime(2026, 8, 31))]

    assert stats.top_commands(entries, limit=1) == [("background", 1)]


def test_group_by_week():
    entries = [
        ("background", datetime(2026, 8, 31)),  # Monday, week of 2026-08-31
        ("clipsave", datetime(2026, 9, 2)),  # Wednesday, same week
        ("background", datetime(2026, 8, 24)),  # previous week
    ]

    groups = stats.group_by_week(entries)

    assert set(groups.keys()) == {date(2026, 8, 31), date(2026, 8, 24)}
    assert len(groups[date(2026, 8, 31)]) == 2
    assert len(groups[date(2026, 8, 24)]) == 1
