import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from cases.wins import daterename
from core import stats
from tests.msg_files import write_msg

MTIME = datetime(2026, 11, 2, 9, 41, 10)
MTIME_PREFIX = "2026-11-02_09-41-10_"
EXIF_TAKEN = "2026:09:26 14:05:33"
EXIF_PREFIX = "2026-09-26_14-05-33_"
REPO_ROOT = Path(__file__).resolve().parent.parent


def set_mtime(path, when=MTIME):
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def make_text_file(folder, name, content="x"):
    path = folder / name
    path.write_text(content, encoding="utf-8")
    set_mtime(path)
    return path


def make_jpeg(folder, name, taken=EXIF_TAKEN):
    path = folder / name
    image = Image.new("RGB", (4, 4), "red")
    exif = Image.Exif()
    if taken:
        exif.get_ifd(daterename.EXIF_IFD)[daterename.EXIF_DATETIME_ORIGINAL] = taken
    image.save(path, "JPEG", exif=exif)
    set_mtime(path)
    return path


def names(folder):
    # conftest points Path.home() at tmp_path, so usage stats land in
    # tmp_path/.boring-stuff - not part of what's being renamed.
    return sorted(p.name for p in folder.iterdir() if p.name != ".boring-stuff")


@pytest.fixture
def default_format(monkeypatch):
    # Never read the developer's real BoringStuff.yml.
    monkeypatch.setattr(daterename, "load_format", lambda: daterename.DEFAULT_FORMAT)


pytestmark = pytest.mark.usefixtures("default_format")


# --- date sources ----------------------------------------------------------


def test_default_uses_modification_time_for_any_file(tmp_path):
    make_text_file(tmp_path, "invoice.pdf")

    daterename.main([str(tmp_path / "invoice.pdf")])

    assert names(tmp_path) == [f"{MTIME_PREFIX}invoice.pdf"]


def test_default_ignores_exif_even_on_photos(tmp_path):
    make_jpeg(tmp_path, "IMG_4821.jpg")

    daterename.main([str(tmp_path / "IMG_4821.jpg")])

    assert names(tmp_path) == [f"{MTIME_PREFIX}IMG_4821.jpg"]


def test_created_uses_the_creation_time(tmp_path, monkeypatch):
    path = make_text_file(tmp_path, "scan001.pdf")
    monkeypatch.setattr(daterename, "created_time", lambda p: datetime(2025, 1, 2, 3, 4, 5))

    daterename.main(["--created", str(path)])

    assert names(tmp_path) == ["2025-01-02_03-04-05_scan001.pdf"]


def test_created_time_reads_the_real_file_stat(tmp_path):
    path = make_text_file(tmp_path, "a.txt")
    stat = path.stat()
    expected = datetime.fromtimestamp(getattr(stat, "st_birthtime", stat.st_ctime))

    assert daterename.created_time(path) == expected


def test_exif_uses_the_photo_date(tmp_path):
    make_jpeg(tmp_path, "IMG_4821.jpg")

    daterename.main(["--exif", str(tmp_path / "IMG_4821.jpg")])

    assert names(tmp_path) == [f"{EXIF_PREFIX}IMG_4821.jpg"]


def test_exif_falls_back_to_mtime_for_a_jpeg_without_exif_and_a_non_image(tmp_path, capsys):
    make_jpeg(tmp_path, "screenshot.jpg", taken=None)
    make_text_file(tmp_path, "notes.txt")
    make_jpeg(tmp_path, "IMG_4821.jpg")

    daterename.main(["--exif", str(tmp_path)])

    assert names(tmp_path) == [
        f"{EXIF_PREFIX}IMG_4821.jpg",
        f"{MTIME_PREFIX}notes.txt",
        f"{MTIME_PREFIX}screenshot.jpg",
    ]
    out = capsys.readouterr().out
    assert "Renamed 3, skipped 0, failed 0." in out
    assert "2 files without EXIF, used file modification time." in out


def test_no_exif_note_when_every_photo_had_exif(tmp_path, capsys):
    make_jpeg(tmp_path, "IMG_1.jpg")

    daterename.main(["--exif", str(tmp_path)])

    assert "without EXIF" not in capsys.readouterr().out


def test_exif_time_of_a_garbage_image_is_none(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not really a jpeg")

    assert daterename.exif_time(path) is None


def test_created_and_exif_together_are_rejected(tmp_path):
    path = make_text_file(tmp_path, "a.txt")

    with pytest.raises(SystemExit) as exc_info:
        daterename.main(["--created", "--exif", str(path)])

    assert exc_info.value.code != 0
    assert names(tmp_path) == ["a.txt"]


# --- behaviour -------------------------------------------------------------


def test_already_prefixed_file_is_skipped_so_running_twice_does_not_double_prefix(tmp_path, capsys):
    make_text_file(tmp_path, "a.txt")

    daterename.main([str(tmp_path)])
    set_mtime(tmp_path / f"{MTIME_PREFIX}a.txt", datetime(2030, 1, 1))
    capsys.readouterr()
    daterename.main([str(tmp_path)])

    assert names(tmp_path) == [f"{MTIME_PREFIX}a.txt"]
    assert "Renamed 0, skipped 1, failed 0." in capsys.readouterr().out


def test_has_date_prefix():
    fmt = daterename.DEFAULT_FORMAT
    assert daterename.has_date_prefix("2026-09-26_14-05-33_IMG.jpg", fmt)
    assert not daterename.has_date_prefix("2026-09-26_14-05-33.jpg", fmt)
    assert not daterename.has_date_prefix("2026-13-45_99-99-99_IMG.jpg", fmt)
    assert not daterename.has_date_prefix("IMG_4821.jpg", fmt)


@pytest.mark.parametrize("day", [datetime(2026, 5, 5), datetime(2026, 9, 26)])
def test_a_variable_width_format_is_not_prefixed_twice(tmp_path, day):
    fmt = "%d %B %Y"  # "05 May 2026" is shorter than "26 September 2026"
    photo = tmp_path / "x.jpg"
    photo.write_bytes(b"")
    os.utime(photo, (day.timestamp(), day.timestamp()))

    daterename.rename_files([photo], daterename.SOURCE_MODIFIED, fmt)
    [once] = list(tmp_path.iterdir())
    daterename.rename_files([once], daterename.SOURCE_MODIFIED, fmt)

    assert [p.name for p in tmp_path.iterdir()] == [f"{day.strftime(fmt)}_x.jpg"]


def test_name_collision_gets_a_numeric_suffix_and_never_overwrites(tmp_path):
    make_text_file(tmp_path, "a.txt", "new")
    existing = tmp_path / f"{MTIME_PREFIX}a.txt"
    existing.write_text("old", encoding="utf-8")

    daterename.main([str(tmp_path / "a.txt")])

    assert existing.read_text(encoding="utf-8") == "old"
    assert (tmp_path / f"{MTIME_PREFIX}a (1).txt").read_text(encoding="utf-8") == "new"


def test_dry_run_changes_nothing(tmp_path, capsys):
    make_text_file(tmp_path, "a.txt")
    make_jpeg(tmp_path, "IMG_1.jpg")

    daterename.main(["--dry-run", "--exif", str(tmp_path)])

    assert names(tmp_path) == ["IMG_1.jpg", "a.txt"]
    out = capsys.readouterr().out
    assert f"a.txt -> {MTIME_PREFIX}a.txt" in out
    assert f"IMG_1.jpg -> {EXIF_PREFIX}IMG_1.jpg" in out
    assert "Would rename 2" in out


def test_folder_renames_only_files_directly_in_it(tmp_path):
    make_text_file(tmp_path, "top.txt")
    sub = tmp_path / "sub"
    sub.mkdir()
    make_text_file(sub, "deep.txt")

    daterename.main([str(tmp_path)])

    assert names(tmp_path) == [f"{MTIME_PREFIX}top.txt", "sub"]
    assert names(sub) == ["deep.txt"]


def test_folder_leaves_explorer_housekeeping_files_alone(tmp_path):
    make_text_file(tmp_path, "desktop.ini")
    make_text_file(tmp_path, "Thumbs.db")

    daterename.main([str(tmp_path)])

    assert names(tmp_path) == ["Thumbs.db", "desktop.ini"]


def test_custom_format_from_config(tmp_path, monkeypatch):
    monkeypatch.setattr(daterename, "load_format", lambda: "%Y%m%d")
    make_text_file(tmp_path, "a.txt")

    daterename.main([str(tmp_path)])
    daterename.main([str(tmp_path)])

    assert names(tmp_path) == ["20261102_a.txt"]


def test_load_format_reads_config_or_defaults(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(daterename, "load_config", lambda name: {})
    assert daterename.load_format() == daterename.DEFAULT_FORMAT

    monkeypatch.setattr(daterename, "load_config", lambda name: {"daterename": {"format": "%Y"}})
    assert daterename.load_format() == "%Y"


def test_failed_rename_is_reported_and_exits_non_zero(tmp_path, monkeypatch, capsys):
    make_text_file(tmp_path, "a.txt")

    def refuse(self, target):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "rename", refuse)

    with pytest.raises(SystemExit) as exc_info:
        daterename.main([str(tmp_path)])

    assert exc_info.value.code != 0
    out = capsys.readouterr().out
    assert "Failed: a.txt" in out
    assert "failed 1." in out


def test_path_with_spaces_split_across_arguments(tmp_path):
    folder = tmp_path / "My Photos"
    folder.mkdir()
    make_text_file(folder, "a.txt")

    daterename.main(str(folder).split(" "))

    assert names(folder) == [f"{MTIME_PREFIX}a.txt"]


def test_nonexistent_path_prints_message_and_exits_non_zero(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc_info:
        daterename.main([str(tmp_path / "nope")])

    assert exc_info.value.code != 0
    assert "does not exist" in capsys.readouterr().out


def test_main_records_usage(tmp_path):
    make_text_file(tmp_path, "a.txt")

    daterename.main([str(tmp_path)])

    assert [command for command, _ts in stats.read_usage_entries()] == ["daterename"]


# --- real end-to-end -------------------------------------------------------


def test_e2e_real_command_on_a_temp_folder(tmp_path):
    folder = tmp_path / "photos"
    folder.mkdir()
    make_jpeg(folder, "IMG_4821.jpg")
    make_text_file(folder, "notes.txt")
    # Point the subprocess's home at tmp_path so it neither reads the real
    # BoringStuff.yml nor writes to the real usage stats.
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}

    result = subprocess.run(
        [sys.executable, "-m", "cases.wins.daterename", "--exif", str(folder)],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert names(folder) == [f"{EXIF_PREFIX}IMG_4821.jpg", f"{MTIME_PREFIX}notes.txt"]
    assert "1 file without EXIF" in result.stdout


# --- --sent: the date a .msg email was sent (issue #188) ---

SENT = datetime(2026, 12, 30, 9, 15, 20, tzinfo=UTC)
SENT_PREFIX = SENT.astimezone().strftime("%Y-%m-%d_%H-%M-%S_")


def test_sent_renames_an_email_by_its_sent_date_in_local_time(tmp_path, default_format):
    set_mtime(write_msg(tmp_path / "Invoice.msg", SENT))

    daterename.main(["--sent", str(tmp_path / "Invoice.msg")])
    daterename.main(["--sent", str(tmp_path / f"{SENT_PREFIX}Invoice.msg")])  # again: already dated

    assert names(tmp_path) == [f"{SENT_PREFIX}Invoice.msg"]


def test_sent_on_a_folder_renames_only_emails(tmp_path, default_format):
    write_msg(tmp_path / "a.msg", SENT)
    write_msg(tmp_path / "b.MSG", SENT)
    make_text_file(tmp_path, "notes.txt")

    daterename.main(["--sent", str(tmp_path)])

    assert names(tmp_path) == [f"{SENT_PREFIX}a.msg", f"{SENT_PREFIX}b.MSG", "notes.txt"]


def test_sent_leaves_drafts_and_broken_emails_alone_and_lists_them(tmp_path, default_format, capsys):
    write_msg(tmp_path / "draft.msg")
    (tmp_path / "broken.msg").write_bytes(b"not an email")
    write_msg(tmp_path / "ok.msg", SENT)

    with pytest.raises(SystemExit):
        daterename.main(["--sent", str(tmp_path)])

    assert names(tmp_path) == [f"{SENT_PREFIX}ok.msg", "broken.msg", "draft.msg"]
    out = capsys.readouterr().out
    assert "Not renamed (no sent date): draft.msg" in out
    assert "Failed: broken.msg" in out
    assert "Renamed 1, skipped 0, failed 1.\n1 email without a sent date, not renamed." in out


@pytest.mark.parametrize("empty", [datetime(1601, 1, 1, tzinfo=UTC), datetime(4500, 8, 31, 23, 59, tzinfo=UTC)])
def test_sent_treats_an_empty_date_as_no_date(tmp_path, default_format, capsys, empty):
    write_msg(tmp_path / "m.msg", empty)

    daterename.main(["--sent", str(tmp_path)])

    assert names(tmp_path) == ["m.msg"]
    assert "Not renamed (no sent date): m.msg" in capsys.readouterr().out


def test_sent_refuses_a_file_that_is_not_an_email(tmp_path, default_format, capsys):
    path = make_text_file(tmp_path, "notes.txt")

    with pytest.raises(SystemExit):
        daterename.main(["--sent", str(path)])

    assert path.exists()
    assert "is not a .msg file" in capsys.readouterr().out
