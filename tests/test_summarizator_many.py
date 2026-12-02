# summarizator: several files into one combined summary (issue #85), and the
# collector behind the Explorer menu item (--collect). No test calls the real
# Claude (subprocess.run is faked); the collector's clock and sleep are faked.

import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

import pytest

from cases.devs import summarizator
from core import stats

DETECTION_PREFIX = "Language detection only"
FILES_PREFIX = "Files mode"


class FakeClaude:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, cmd, **kwargs):
        prompt = kwargs["input"]
        with self.lock:
            self.calls.append(prompt)
        if prompt.startswith(DETECTION_PREFIX):
            reply = "English"
        elif prompt.startswith(FILES_PREFIX):
            reply = "## Analyzed files\n- all\n\n## Summary\n- common\n\n## Next actions\n- [ ] act\n\n## Per file"
        else:
            name = re.search(r"^Document: (.+)$", prompt, re.MULTILINE).group(1)
            mode = "combined" if "Combine mode" in prompt else "part" if "Part mode" in prompt else "whole"
            reply = f"## Summary\n- {mode} of {name}\n\n## Next actions\n- [ ] act"
        return subprocess.CompletedProcess(cmd, 0, stdout=reply, stderr="")

    @property
    def prompts(self):
        return [p for p in self.calls if not p.startswith(DETECTION_PREFIX)]

    @property
    def files_prompts(self):
        return [p for p in self.calls if p.startswith(FILES_PREFIX)]


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(summarizator.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(summarizator.subprocess, "run", fake)
    return fake


def write(path, text="Some text worth summarizing."):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def summaries_in(folder):
    return sorted(folder.glob("summary_*.md"))


# --- choosing the files -------------------------------------------------------


def test_several_files_make_one_timestamped_summary(tmp_path, claude, capsys):
    a = write(tmp_path / "b notes.txt")
    b = write(tmp_path / "a.md", "# Title\n\nBody")

    summarizator.main([str(a), str(b)])

    saved = summaries_in(tmp_path)
    assert len(saved) == 1
    assert re.fullmatch(r"summary_\d{4}_\d{2}_\d{2}___\d{2}_\d{2}_\d{2}\.md", saved[0].name)
    assert saved[0].read_text(encoding="utf-8").startswith("## Analyzed files")
    assert not list(tmp_path.glob("* - summary*.md"))
    out = capsys.readouterr().out
    assert "Analyzing 2 files:\n  a.md\n  b notes.txt" in out
    assert f"Saved: {saved[0]}" in out


def test_unusable_files_are_skipped_with_a_reason_and_left_out_of_the_summary(tmp_path, claude, capsys):
    good = [write(tmp_path / "one.txt"), write(tmp_path / "two.txt")]
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"\xff\xd8")
    empty = write(tmp_path / "empty.txt", "   ")
    missing = tmp_path / "gone.txt"

    summarizator.main([str(p) for p in [photo, *good, empty, missing]])

    out = capsys.readouterr().out
    assert "Skipped 3 files:" in out
    assert re.search(r"photo\.jpg\s+- unsupported file type", out)
    assert re.search(r"empty\.txt\s+- no extractable text", out)
    assert re.search(r"gone\.txt\s+- file not found", out)
    files_prompt = claude.files_prompts[0]
    assert "photo.jpg" not in files_prompt and "empty.txt" not in files_prompt
    assert len(summaries_in(tmp_path)) == 1


def test_a_damaged_file_is_skipped_not_a_crash(tmp_path, claude, capsys):
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")

    summarizator.main([str(broken), str(write(tmp_path / "a.txt")), str(write(tmp_path / "b.txt"))])

    assert re.search(r"broken\.docx\s+- broken\.docx can't be read", capsys.readouterr().out)


def test_nothing_left_is_an_error_and_writes_nothing(tmp_path, claude, capsys):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"x")

    with pytest.raises(SystemExit) as exc_info:
        summarizator.main([str(photo), str(tmp_path / "gone.pdf")])

    assert exc_info.value.code != 0
    assert "Nothing to analyze" in capsys.readouterr().out
    assert claude.calls == []
    assert not list(tmp_path.glob("*.md"))


def test_one_file_left_behaves_like_the_single_file_command(tmp_path, claude, capsys):
    path = write(tmp_path / "Contract.txt")
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"x")

    summarizator.main([str(photo), str(path)])

    assert (tmp_path / "Contract - summary.md").is_file()
    assert summaries_in(tmp_path) == []
    assert claude.files_prompts == []
    out = capsys.readouterr().out
    assert "Analyzing 1 file:" in out and "Skipped 1 file:" in out


def test_the_same_file_twice_is_read_once(tmp_path, claude):
    path = write(tmp_path / "a.txt")

    summarizator.main([str(path), str(path)])

    assert (tmp_path / "a - summary.md").is_file()


def test_files_are_processed_in_alphabetical_order(tmp_path, claude, capsys):
    names = ["Zeta.txt", "alpha.txt", "Mid.txt"]
    paths = [write(tmp_path / name) for name in names]

    summarizator.main([str(p) for p in paths])

    listing = claude.files_prompts[0].split("<document>")[0]
    assert listing.index("- alpha.txt") < listing.index("- Mid.txt") < listing.index("- Zeta.txt")
    out = capsys.readouterr().out
    assert out.index("File 1/3: alpha.txt") < out.index("File 2/3: Mid.txt") < out.index("File 3/3: Zeta.txt")


# --- how they are summarized ---------------------------------------------------


def test_each_file_is_summarized_then_the_summaries_are_combined(tmp_path, claude):
    a = write(tmp_path / "a.txt", "Alpha text")
    b = write(tmp_path / "b.txt", "Beta text")

    summarizator.main([str(a), str(b)])

    whole = [p for p in claude.prompts if not p.startswith(FILES_PREFIX)]
    assert len(whole) == 2
    assert any("<document>\nAlpha text\n</document>" in p for p in whole)
    files_prompt = claude.files_prompts[0]
    assert "Alpha text" not in files_prompt  # the summaries, not the raw text
    assert "- whole of a.txt" in files_prompt and "- whole of b.txt" in files_prompt
    assert '<file name="a.txt" type="text" size="1 text blocks, 10 characters">' in files_prompt


def test_a_long_file_is_split_and_its_parts_combined_before_the_final_call(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 40)
    long = write(tmp_path / "long.txt", "\n\n".join(f"Paragraph number {i} here." for i in range(4)))
    short = write(tmp_path / "short.txt", "Short one.")

    summarizator.main([str(long), str(short)])

    part_prompts = [p for p in claude.prompts if "Part mode" in p]
    assert len(part_prompts) >= 2 and all("Document: long.txt" in p for p in part_prompts)
    assert len([p for p in claude.prompts if "Combine mode" in p]) == 1
    files_prompt = claude.files_prompts[0]
    assert "- combined of long.txt" in files_prompt and "- whole of short.txt" in files_prompt
    out = capsys.readouterr().out
    assert f"File 1/2: long.txt - long document, split into {len(part_prompts)} parts" in out
    assert "File 1/2 long.txt, part 1/" in out
    assert "long.txt: parts combined done" in out
    assert "Combining all files ..." in out


def test_the_cap_counts_the_parts_of_all_files_before_any_call(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "load_config", lambda name: {"summarizator": {"maxParts": 3}})
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 30)
    a = write(tmp_path / "a.txt", "First paragraph here.\n\nSecond paragraph.")
    b = write(tmp_path / "b.txt", "Third paragraph here.\n\nFourth paragraph.")

    with pytest.raises(SystemExit) as exc_info:
        summarizator.main([str(a), str(b)])

    assert exc_info.value.code != 0
    out = capsys.readouterr().out
    assert "Summarizing these 2 files needs 4 parts, but the limit is 3" in out
    assert "summarizator.maxParts" in out
    assert claude.calls == []
    assert summaries_in(tmp_path) == []


def test_language_is_detected_once_from_all_files(tmp_path, claude):
    summarizator.main([str(write(tmp_path / "a.txt", "Alpha")), str(write(tmp_path / "b.txt", "Beta"))])

    detections = [p for p in claude.calls if p.startswith(DETECTION_PREFIX)]
    assert len(detections) == 1
    assert "Alpha" in detections[0] and "Beta" in detections[0]
    assert all("Output language: English" in p for p in claude.prompts)


def test_files_from_different_folders_are_listed_by_full_path_and_saved_beside_the_first(tmp_path, claude):
    first = write(tmp_path / "x" / "a.txt")
    second = write(tmp_path / "y" / "b.txt")

    summarizator.main([str(second), str(first)])

    assert len(summaries_in(tmp_path / "x")) == 1
    assert f"- {first.resolve()}" in claude.files_prompts[0]
    assert f"- {second.resolve()}" in claude.files_prompts[0]


def test_an_existing_summary_of_the_same_second_is_never_overwritten(tmp_path):
    document = summarizator.Document(tmp_path / "a.txt", ["x"], "1 text blocks")
    now = datetime(2026, 11, 30, 14, 5, 33)
    existing = tmp_path / "summary_2026_11_30___14_05_33.md"
    existing.write_text("keep", encoding="utf-8")

    path = summarizator.multi_summary_path([document], now)

    assert path == tmp_path / "summary_2026_11_30___14_05_33 (1).md"
    assert existing.read_text(encoding="utf-8") == "keep"


def test_usage_is_recorded_once_per_run(tmp_path, claude):
    summarizator.main([str(write(tmp_path / "a.txt")), str(write(tmp_path / "b.txt"))])

    assert [command for command, _ts in stats.read_usage_entries()] == ["summarizator"]


# --- command line paths ---------------------------------------------------------


def test_quoted_paths_with_spaces_are_separate_files(tmp_path):
    a = write(tmp_path / "My Docs" / "a b.txt")
    b = write(tmp_path / "My Docs" / "c d.txt")

    assert summarizator.parse_paths([str(a), str(b)]) == [a, b]


def test_one_unquoted_path_with_spaces_still_works(tmp_path):
    path = write(tmp_path / "My Docs" / "a b.txt")

    assert summarizator.parse_paths(str(path).split(" ")) == [path]


# --- the collector (--collect) --------------------------------------------------


class FakeTime:
    """A clock that only moves when sleep() is called; `on_sleep` runs at
    each sleep, to let "other instances" hand over paths meanwhile."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.sleeps = 0
        self.on_sleep = on_sleep

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep(self.sleeps)
        self.now += seconds


def test_the_first_instance_collects_until_a_quiet_window_passes(tmp_path):
    spool = tmp_path / summarizator.SPOOL_NAME
    arrivals = {3: tmp_path / "b.txt", 12: tmp_path / "c.txt"}  # sleep number -> handed-over path
    fake = FakeTime(lambda n: arrivals.get(n) and summarizator.hand_over(arrivals[n], spool))

    paths = summarizator.collect(tmp_path / "a.txt", tmp_path, quiet_window=1.0, clock=fake.clock, sleep=fake.sleep)

    assert paths == [tmp_path / "a.txt", tmp_path / "b.txt", tmp_path / "c.txt"]
    assert fake.sleeps >= 12 + 9  # kept listening ~1 s after the last arrival
    assert not (tmp_path / summarizator.LOCK_NAME).exists()  # released
    assert list(spool.iterdir()) == []


def test_a_path_handed_over_while_releasing_is_still_collected(tmp_path, monkeypatch):
    spool = tmp_path / summarizator.SPOOL_NAME
    late = tmp_path / "late.txt"
    real_unlink = summarizator.Path.unlink

    def unlink_then_arrive(self, *args, **kwargs):
        real_unlink(self, *args, **kwargs)
        if self.name == summarizator.LOCK_NAME:
            summarizator.hand_over(late, spool)

    monkeypatch.setattr(summarizator.Path, "unlink", unlink_then_arrive)
    fake = FakeTime()

    paths = summarizator.collect(tmp_path / "a.txt", tmp_path, clock=fake.clock, sleep=fake.sleep)

    assert paths == [tmp_path / "a.txt", late]


def test_another_instance_hands_its_path_over_and_exits_with_the_distinct_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(summarizator, "state_dir", lambda: tmp_path)
    (tmp_path / summarizator.LOCK_NAME).write_text(f"{os.getpid()} {time.time()}", encoding="utf-8")
    path = write(tmp_path / "doc folder" / "b.txt")

    with pytest.raises(SystemExit) as exc_info:
        summarizator.main(["--collect", *str(path).split(" ")])

    assert exc_info.value.code == summarizator.HANDED_OVER_EXIT_CODE == 3
    assert summarizator.drain_spool(tmp_path / summarizator.SPOOL_NAME) == [path]
    assert stats.read_usage_entries() == []  # only the collector records usage


def test_a_stale_lock_of_a_dead_process_is_taken_over(tmp_path, monkeypatch):
    monkeypatch.setattr(summarizator, "process_alive", lambda pid: False)
    lock = tmp_path / summarizator.LOCK_NAME
    lock.write_text(f"12345 {time.time()}", encoding="utf-8")
    fake = FakeTime()

    paths = summarizator.collect(tmp_path / "a.txt", tmp_path, clock=fake.clock, sleep=fake.sleep)

    assert paths == [tmp_path / "a.txt"]
    assert not lock.exists()


def test_a_lock_older_than_the_limit_is_stale_even_if_its_process_lives():
    assert summarizator.lock_is_stale(f"{os.getpid()} 0", summarizator.STALE_LOCK_SECONDS + 1)
    assert not summarizator.lock_is_stale(f"{os.getpid()} 0", 5)
    assert not summarizator.lock_is_stale("", 5)  # still being written


def test_process_alive():
    assert summarizator.process_alive(os.getpid())
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    assert not summarizator.process_alive(process.pid)


def test_a_later_selection_starts_a_new_collector(tmp_path):
    fake = FakeTime()
    summarizator.collect(tmp_path / "a.txt", tmp_path, clock=fake.clock, sleep=fake.sleep)

    paths = summarizator.collect(tmp_path / "b.txt", tmp_path, clock=fake.clock, sleep=fake.sleep)

    assert paths == [tmp_path / "b.txt"]


def test_a_handed_over_path_is_taken_back_if_the_collector_already_left(tmp_path, monkeypatch):
    # The lock exists when we look, but is gone by the time our path is in
    # the spool: take the path back and collect it ourselves.
    lock = tmp_path / summarizator.LOCK_NAME
    lock.write_text(f"{os.getpid()} {time.time()}", encoding="utf-8")
    real_hand_over = summarizator.hand_over

    def hand_over_then_collector_leaves(path, spool):
        handed = real_hand_over(path, spool)
        lock.unlink()
        return handed

    monkeypatch.setattr(summarizator, "hand_over", hand_over_then_collector_leaves)
    fake = FakeTime()

    paths = summarizator.collect(tmp_path / "b.txt", tmp_path, clock=fake.clock, sleep=fake.sleep)

    assert paths == [tmp_path / "b.txt"]
    assert list((tmp_path / summarizator.SPOOL_NAME).glob("*.path")) == []


def test_collect_then_summarize_all_collected_files(tmp_path, monkeypatch, claude):
    monkeypatch.setattr(summarizator, "state_dir", lambda: tmp_path / "state")
    a, b = write(tmp_path / "a.txt"), write(tmp_path / "b.txt")
    monkeypatch.setattr(summarizator, "QUIET_WINDOW", 0.3)
    monkeypatch.setattr(summarizator, "POLL_INTERVAL", 0.02)
    summarizator.hand_over(b, tmp_path / "state" / summarizator.SPOOL_NAME)

    summarizator.main(["--collect", str(a)])

    assert len(summaries_in(tmp_path)) == 1
    assert len(claude.files_prompts) == 1


def test_old_leftovers_in_the_spool_are_dropped(tmp_path):
    spool = tmp_path / summarizator.SPOOL_NAME
    handed = summarizator.hand_over(tmp_path / "old.txt", spool)
    old = time.time() - summarizator.STALE_LOCK_SECONDS - 10
    os.utime(handed, (old, old))

    assert summarizator.drain_spool(spool) == []
    assert list(spool.iterdir()) == []
