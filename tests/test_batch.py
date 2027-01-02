from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from cases.devs import batch


def fake_result(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 1, 10, 15, 32)

    monkeypatch.setattr(batch, "datetime", FixedDateTime)


FAKE_COMMANDS = {"cmd-a", "cmd-b", "cmd-c", "bad-cmd", "good-cmd"}


@pytest.fixture(autouse=True)
def fake_commands(request, monkeypatch):
    """Most tests queue made-up command names: treat them as installed
    boring-stuff commands whose executable is just their name. Tests marked
    real_commands use the real lookup (and the real noop)."""
    if request.node.get_closest_marker("real_commands"):
        return
    monkeypatch.setattr(batch, "queueable_commands", lambda: set(FAKE_COMMANDS))
    monkeypatch.setattr(batch, "find_executable", lambda name: name)


# --- read_queue / remove_completed_line ---


def test_read_queue_returns_none_when_file_missing(tmp_path):
    assert batch.read_queue(tmp_path / "toProcess.txt") is None


def test_read_queue_skips_blank_and_comment_lines(tmp_path):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\n\n# a comment\n  \ncmd-b\n#cmd-c\n", encoding="utf-8")

    assert batch.read_queue(queue_path) == ["cmd-a", "cmd-b"]


def test_read_queue_returns_empty_list_for_all_comment_file(tmp_path):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("# nothing here\n\n", encoding="utf-8")

    assert batch.read_queue(queue_path) == []


def test_removing_a_line_leaves_the_rest_as_it_is(tmp_path):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_bytes(b"# morning\r\ncmd-a\r\n\r\ncmd-b")

    batch.remove_completed_line(queue_path, "cmd-a")

    assert queue_path.read_bytes() == b"# morning\r\n\r\ncmd-b"
    assert not queue_path.with_suffix(".txt.tmp").exists()


def test_removing_the_last_line_leaves_an_empty_file(tmp_path):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\n", encoding="utf-8")

    batch.remove_completed_line(queue_path, "cmd-a")

    assert queue_path.read_bytes() == b""


def test_removing_a_line_retries_past_a_transient_permission_error(tmp_path, monkeypatch):
    # A real, observed Windows quirk: os.replace() can transiently raise
    # PermissionError (antivirus/indexer briefly holding the temp file)
    # even though nothing is actually wrong - it must be retried rather
    # than propagate the first failure.
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\ncmd-b\n", encoding="utf-8")
    real_replace = Path.replace
    calls = []

    def flaky_replace(self, target):
        calls.append(self)
        if len(calls) < 3:
            raise PermissionError("simulated transient lock")
        return real_replace(self, target)

    monkeypatch.setattr(batch, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(Path, "replace", flaky_replace)

    batch.remove_completed_line(queue_path, "cmd-a")

    assert len(calls) == 3
    assert batch.read_queue(queue_path) == ["cmd-b"]


def test_removing_a_line_gives_up_after_repeated_permission_errors(tmp_path, monkeypatch):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\n", encoding="utf-8")

    def always_fails(self, target):
        raise PermissionError("simulated persistent lock")

    monkeypatch.setattr(batch, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(Path, "replace", always_fails)

    with pytest.raises(PermissionError):
        batch.remove_completed_line(queue_path, "cmd-a")


# --- process_queue_file: ordering / logging ---


def test_runs_commands_in_order(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\ncmd-b\ncmd-c\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: calls.append(line) or fake_result())

    exit_code = batch.process_queue_file(tmp_path)

    assert exit_code == 0
    assert calls == [["cmd-a"], ["cmd-b"], ["cmd-c"]]


def test_successful_command_appends_to_processed_log(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=0))

    batch.process_queue_file(tmp_path)

    processed = tmp_path / "logs" / "2026-09-01_processed.txt"
    assert processed.read_text(encoding="utf-8") == "cmd-a\n"
    assert not (tmp_path / "logs" / "2026-09-01_errors.txt").exists()


def test_failed_command_appends_to_errors_log_verbatim(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a --flag\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=1))

    batch.process_queue_file(tmp_path)

    errors = tmp_path / "logs" / "2026-09-01_errors.txt"
    assert errors.read_text(encoding="utf-8") == "cmd-a --flag\n"
    assert not (tmp_path / "logs" / "2026-09-01_processed.txt").exists()


def test_failed_command_writes_diagnostics_block(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(
        batch.subprocess, "run", lambda line, **kw: fake_result(returncode=3, stdout="some output", stderr="boom")
    )

    batch.process_queue_file(tmp_path)

    content = (tmp_path / "logs" / "2026-09-01_errors_logs.txt").read_text(encoding="utf-8")
    assert "[2026-09-01 10:15:32] cmd-a" in content
    assert "exit code: 3" in content
    assert "stderr:" in content
    assert "boom" in content
    assert "stdout:" in content
    assert "some output" in content


def test_successful_command_adds_nothing_to_errors_logs(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=0))

    batch.process_queue_file(tmp_path)

    assert not (tmp_path / "logs" / "2026-09-01_errors_logs.txt").exists()


def test_diagnostics_block_omits_stdout_section_when_empty(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=1, stdout="", stderr="boom"))

    batch.process_queue_file(tmp_path)

    content = (tmp_path / "logs" / "2026-09-01_errors_logs.txt").read_text(encoding="utf-8")
    assert "stdout:" not in content


def test_logs_are_appended_across_multiple_runs_same_day(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=0))
    batch.process_queue_file(tmp_path)

    (tmp_path / "toProcess.txt").write_text("cmd-b\n", encoding="utf-8")
    batch.process_queue_file(tmp_path)

    processed = tmp_path / "logs" / "2026-09-01_processed.txt"
    assert processed.read_text(encoding="utf-8") == "cmd-a\ncmd-b\n"


def test_continues_running_after_a_failure(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("bad-cmd\ngood-cmd\n", encoding="utf-8")
    monkeypatch.setattr(
        batch.subprocess, "run", lambda line, **kw: fake_result(returncode=1 if line == ["bad-cmd"] else 0)
    )

    batch.process_queue_file(tmp_path)

    assert "good-cmd" in (tmp_path / "logs" / "2026-09-01_processed.txt").read_text(encoding="utf-8")
    assert "bad-cmd" in (tmp_path / "logs" / "2026-09-01_errors.txt").read_text(encoding="utf-8")


# --- process_queue_file: queue rewrite behavior ---


def test_queue_is_empty_after_a_full_successful_run(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\ncmd-b\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=0))

    batch.process_queue_file(tmp_path)

    assert batch.read_queue(tmp_path / "toProcess.txt") == []


def test_queue_is_rewritten_before_the_next_command_starts(tmp_path, monkeypatch):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\ncmd-b\ncmd-c\n", encoding="utf-8")
    seen_before_second_call = []

    def fake_run(line, **kw):
        if line == ["cmd-b"]:
            seen_before_second_call.append(batch.read_queue(queue_path))
        return fake_result()

    monkeypatch.setattr(batch.subprocess, "run", fake_run)

    batch.process_queue_file(tmp_path)

    assert seen_before_second_call == [["cmd-b", "cmd-c"]]


def test_completed_command_line_is_removed_even_on_failure(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("bad-cmd\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=1))

    batch.process_queue_file(tmp_path)

    assert batch.read_queue(tmp_path / "toProcess.txt") == []


def test_additions_during_a_run_wait_for_the_next_run(tmp_path, monkeypatch):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_bytes(b"# morning\n  cmd-a  \n\ncmd-b\n")
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        if args == ["cmd-a"]:
            with queue_path.open("ab") as f:
                f.write(b"  # later\r\ncmd-a\r\ncmd-c")
            return fake_result(returncode=1)
        return fake_result()

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    batch.process_queue_file(tmp_path)

    assert calls == [["cmd-a"], ["cmd-b"]]
    assert queue_path.read_bytes() == b"# morning\n\n  # later\r\ncmd-a\r\ncmd-c"


@pytest.mark.parametrize("updated", ["cmd-a\ncmd-b\n", "cmd-b\n"])
def test_retry_uses_the_latest_queue(tmp_path, monkeypatch, updated):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\n", encoding="utf-8")
    real_replace = Path.replace

    def locked_once(self, target):
        monkeypatch.setattr(Path, "replace", real_replace)
        target.write_text(updated, encoding="utf-8")
        raise PermissionError("queue in use")

    monkeypatch.setattr(Path, "replace", locked_once)
    monkeypatch.setattr(batch.subprocess, "run", lambda args, **kw: fake_result())
    batch.process_queue_file(tmp_path)

    assert batch.read_queue(queue_path) == ["cmd-b"]
    assert not queue_path.with_suffix(".txt.tmp").exists()


@pytest.mark.parametrize("replacement", ["cmd-b", None])
def test_does_not_overwrite_a_replaced_or_deleted_queue(tmp_path, monkeypatch, replacement):
    queue_path = tmp_path / "toProcess.txt"
    queue_path.write_text("cmd-a\n", encoding="utf-8")

    def fake_run(args, **kw):
        if replacement is None:
            queue_path.unlink()
        else:
            queue_path.write_text(replacement, encoding="utf-8")
        return fake_result()

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    batch.process_queue_file(tmp_path)

    if replacement is None:
        assert not queue_path.exists()
    else:
        assert queue_path.read_text(encoding="utf-8") == replacement


@pytest.mark.parametrize("repaired", [False, True])
def test_a_queue_saved_in_another_encoding_does_not_stop_the_run(tmp_path, monkeypatch, capsys, repaired):
    queue_path = tmp_path / "toProcess.txt"
    text = "# café\ncmd-a\ncmd-b\n"
    queue_path.write_text(text, encoding="utf-8")
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        encoding = "utf-8" if repaired and args == ["cmd-b"] else "cp1250"
        queue_path.write_text(text, encoding=encoding, newline="")
        return fake_result()

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    exit_code = batch.process_queue_file(tmp_path)

    assert calls == [["cmd-a"], ["cmd-b"]]
    logs = tmp_path / "logs"
    assert (logs / "2026-09-01_processed.txt").read_text(encoding="utf-8") == "cmd-a\ncmd-b\n"
    assert "no longer saved as UTF-8" in capsys.readouterr().out
    if repaired:
        assert exit_code == 0
        assert queue_path.read_text(encoding="utf-8") == "# café\n"
        assert not (logs / "2026-09-01_errors_logs.txt").exists()
    else:
        assert exit_code == 1
        assert queue_path.read_bytes() == text.encode("cp1250")
        warning = (logs / "2026-09-01_errors_logs.txt").read_text(encoding="utf-8")
        assert "would run again" in warning
        assert warning.rstrip().endswith("  cmd-a\n  cmd-b")


def test_a_queue_that_stays_locked_does_not_stop_the_run(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\ncmd-b\n", encoding="utf-8")
    calls = []

    def always_fails(self, target):
        raise PermissionError("simulated persistent lock")

    monkeypatch.setattr(batch, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(Path, "replace", always_fails)
    monkeypatch.setattr(batch.subprocess, "run", lambda args, **kw: calls.append(args) or fake_result())

    assert batch.process_queue_file(tmp_path) == 1

    assert calls == [["cmd-a"], ["cmd-b"]]


# --- process_queue_file: edge cases ---


def test_missing_queue_file_prints_message_and_returns_nonzero(tmp_path, capsys):
    exit_code = batch.process_queue_file(tmp_path)

    assert exit_code != 0
    assert "toProcess.txt" in capsys.readouterr().out


def test_empty_queue_reports_nothing_to_do_and_returns_zero(tmp_path, capsys):
    (tmp_path / "toProcess.txt").write_text("# just a comment\n", encoding="utf-8")

    exit_code = batch.process_queue_file(tmp_path)

    assert exit_code == 0
    assert "Nothing to do" in capsys.readouterr().out
    assert not (tmp_path / "logs").exists()


def test_dry_run_lists_commands_without_executing_or_writing_anything(tmp_path, monkeypatch, capsys):
    (tmp_path / "toProcess.txt").write_text("cmd-a\ncmd-b\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: calls.append(line) or fake_result())

    exit_code = batch.process_queue_file(tmp_path, dry_run=True)

    assert exit_code == 0
    assert calls == []
    assert batch.read_queue(tmp_path / "toProcess.txt") == ["cmd-a", "cmd-b"]
    assert not (tmp_path / "logs").exists()
    out = capsys.readouterr().out
    assert "cmd-a" in out
    assert "cmd-b" in out


# --- main ---


def test_main_exits_cleanly_when_config_cannot_be_obtained(monkeypatch, capsys):
    def raise_missing():
        raise batch.MissingConfigError("Cloud folder root is not configured, and no terminal is attached.")

    monkeypatch.setattr(batch, "load_cloud_folder", raise_missing)

    with pytest.raises(SystemExit) as exc_info:
        batch.main([])

    assert exc_info.value.code == 1
    assert "not configured" in capsys.readouterr().out


def test_main_exits_cleanly_when_cloud_folder_not_accessible(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "not-mounted"
    monkeypatch.setattr(batch, "load_cloud_folder", lambda: missing)

    with pytest.raises(SystemExit) as exc_info:
        batch.main([])

    assert exc_info.value.code == 1
    assert "not accessible" in capsys.readouterr().out


def test_main_runs_the_queue_and_exits_zero(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch, "load_cloud_folder", lambda: tmp_path)
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: fake_result(returncode=0))

    with pytest.raises(SystemExit) as exc_info:
        batch.main([])

    assert exc_info.value.code == 0


def test_main_dry_run_flag_is_wired_up(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.setattr(batch, "load_cloud_folder", lambda: tmp_path)
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda line, **kw: calls.append(line) or fake_result())

    with pytest.raises(SystemExit):
        batch.main(["--dry-run"])

    assert calls == []


# --- end-to-end against real noop subprocesses ---


@pytest.mark.real_commands
def test_end_to_end_with_real_noop_and_noop_fail_subprocesses(tmp_path):
    (tmp_path / "toProcess.txt").write_text("noop\nnoop --fail\n", encoding="utf-8")

    exit_code = batch.process_queue_file(tmp_path)

    assert exit_code == 0
    assert batch.read_queue(tmp_path / "toProcess.txt") == []

    processed = (tmp_path / "logs" / "2026-09-01_processed.txt").read_text(encoding="utf-8")
    assert processed == "noop\n"

    errors = (tmp_path / "logs" / "2026-09-01_errors.txt").read_text(encoding="utf-8")
    assert errors == "noop --fail\n"

    errors_logs = (tmp_path / "logs" / "2026-09-01_errors_logs.txt").read_text(encoding="utf-8")
    assert "noop --fail" in errors_logs
    assert "exit code: 1" in errors_logs
    assert "failing as requested" in errors_logs


# --- only boring-stuff commands run (issue #107) ---


@pytest.mark.real_commands
def test_only_the_listed_commands_can_be_queued():
    assert batch.queueable_commands() == {"yt", "summarizator", "noop"}


def test_commands_that_start_batch_or_change_this_pc_are_never_on_the_list():
    assert not batch.QUEUEABLE & batch.NEVER_QUEUEABLE
    assert {"batch", "batch-schedule", "boring-setup", "config-backup", "prune-branches", "background"} <= (
        batch.NEVER_QUEUEABLE
    )


@pytest.mark.real_commands
@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (r"move-to -s C:\Users\me\Documents", "'move-to' can't run from the queue"),
        ("batch-schedule --run", "batch-schedule can't be queued"),
        ("boring-setup taskbar", "boring-setup can't be queued"),
        ("config-backup", "config-backup can't be queued"),
        ("prune-branches", "prune-branches can't be queued"),
        ("background", "background can't be queued"),
        ("stats", "'stats' can't run from the queue - only these commands do: noop, summarizator, yt"),
    ],
)
def test_installed_commands_off_the_list_are_refused(line, reason):
    result = batch.resolve_line(line)

    assert isinstance(result, batch.Refused)
    assert reason in result.reason


def test_a_queued_command_runs_with_the_inside_batch_marker(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text("cmd-a\n", encoding="utf-8")
    monkeypatch.delenv(batch.IN_BATCH, raising=False)
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda args, **kw: calls.append(kw) or fake_result())

    batch.process_queue_file(tmp_path)

    assert calls[0]["env"][batch.IN_BATCH] == "1"
    assert batch.IN_BATCH not in batch.os.environ  # only the child gets it


def test_batch_refuses_to_start_inside_a_queued_run(monkeypatch, capsys):
    monkeypatch.setenv(batch.IN_BATCH, "1")
    monkeypatch.setattr(batch, "load_cloud_folder", lambda: pytest.fail("the queue must not be read"))

    with pytest.raises(SystemExit) as exit_info:
        batch.main([])

    assert exit_info.value.code == 1
    assert "can't start from a queued command" in capsys.readouterr().out


@pytest.mark.real_commands
def test_find_executable_looks_only_in_the_projects_scripts_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "scripts_folder", lambda: tmp_path)
    monkeypatch.setenv("PATH", str(Path(batch.sys.executable).parent))  # noop is on PATH, but not in tmp_path

    assert batch.find_executable("noop") is None


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("cmd-a", ["cmd-a"]),
        (r'cmd-a "C:\My Files\report.pdf" --flag', ["cmd-a", r"C:\My Files\report.pdf", "--flag"]),
        (r"cmd-a C:\temp\a.txt", ["cmd-a", r"C:\temp\a.txt"]),
        ("cmd-a 'two words'", ["cmd-a", "two words"]),
    ],
)
def test_split_line_keeps_quoted_words_and_windows_paths(line, words):
    assert batch.split_line(line) == words


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("calc", "'calc' can't run from the queue"),
        ("python -c print(1)", "'python' can't run from the queue"),
        ("batch", "batch can't be queued"),
        ('cmd-a "unclosed', "can't read the line"),
    ],
)
def test_lines_that_are_not_boring_stuff_commands_are_refused(line, reason):
    result = batch.resolve_line(line)

    assert isinstance(result, batch.Refused)
    assert reason in result.reason


def test_a_command_missing_from_the_scripts_folder_is_refused(monkeypatch):
    monkeypatch.setattr(batch, "find_executable", lambda name: None)

    result = batch.resolve_line("cmd-a")

    assert isinstance(result, batch.Refused)
    assert "is not installed" in result.reason


def test_the_command_is_started_from_its_own_path_without_a_shell(tmp_path, monkeypatch):
    (tmp_path / "toProcess.txt").write_text('cmd-a "x y" & calc\n', encoding="utf-8")
    monkeypatch.setattr(batch, "find_executable", lambda name: rf"C:\venv\Scripts\{name}.exe")
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda args, **kw: calls.append((args, kw)) or fake_result())

    batch.process_queue_file(tmp_path)

    args, kwargs = calls[0]
    assert args == [r"C:\venv\Scripts\cmd-a.exe", "x y", "&", "calc"]  # "&" is just an argument
    assert not kwargs.get("shell")
    assert kwargs["creationflags"] == getattr(batch.subprocess, "CREATE_NO_WINDOW", 0)


def test_a_refused_line_is_logged_and_removed_and_the_queue_goes_on(tmp_path, monkeypatch, capsys):
    (tmp_path / "toProcess.txt").write_text("calc\ncmd-a\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(batch.subprocess, "run", lambda args, **kw: calls.append(args) or fake_result())

    assert batch.process_queue_file(tmp_path) == 0

    assert calls == [["cmd-a"]]
    assert batch.read_queue(tmp_path / "toProcess.txt") == []
    logs = tmp_path / "logs"
    assert (logs / "2026-09-01_errors.txt").read_text(encoding="utf-8") == "calc\n"
    assert (logs / "2026-09-01_processed.txt").read_text(encoding="utf-8") == "cmd-a\n"
    diagnostics = (logs / "2026-09-01_errors_logs.txt").read_text(encoding="utf-8")
    assert "[2026-09-01 10:15:32] calc\nnot run: 'calc' can't run from the queue" in diagnostics
    assert "not run: 'calc' can't run from the queue" in capsys.readouterr().out


def test_dry_run_marks_the_lines_that_would_not_run(tmp_path, monkeypatch, capsys):
    (tmp_path / "toProcess.txt").write_text("cmd-a\ndel /q C:/x\n", encoding="utf-8")
    monkeypatch.setattr(batch.subprocess, "run", lambda *a, **kw: pytest.fail("dry run ran something"))

    batch.process_queue_file(tmp_path, dry_run=True)

    out = capsys.readouterr().out
    assert "  cmd-a\n" in out
    assert "del /q C:/x    <- not run: 'del' can't run from the queue" in out


@pytest.mark.real_commands
def test_end_to_end_a_shell_command_in_the_queue_does_not_run(tmp_path):
    marker = tmp_path / "pwned.txt"
    (tmp_path / "toProcess.txt").write_text(f'noop & echo x > "{marker}"\necho x > "{marker}"\n', encoding="utf-8")

    batch.process_queue_file(tmp_path)

    assert not marker.exists()
    errors = (tmp_path / "logs" / "2026-09-01_errors.txt").read_text(encoding="utf-8")
    assert errors.startswith("echo x")
    processed = (tmp_path / "logs" / "2026-09-01_processed.txt").read_text(encoding="utf-8")
    assert processed.startswith("noop &")  # noop ran, with "&", "echo", ... as ignored arguments
