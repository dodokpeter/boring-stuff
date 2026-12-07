# config-backup (issue #77): back up BoringStuff.yml and usage.jsonl to
# <cloud.folder>/config-backup/<computer>/, keep the newest 5 copies, list
# them, and restore one with a .bak and a confirmation. Home is a tmp_path
# (tests/conftest.py); the cloud folder is another tmp folder.

from datetime import datetime, timedelta

import pytest

from cases.devs import config_backup
from core.configuration import user_conf

CONFIG = "# my settings\ncloud:\n  folder: C:\\Drive\nsummarizator:\n  maxParts: 7\n"
USAGE = '{"command": "yt", "timestamp": "2026-11-30T10:00:00"}\n'


@pytest.fixture
def home(isolated_usage_stats):
    folder = isolated_usage_stats / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(CONFIG, encoding="utf-8")
    (folder / "usage.jsonl").write_text(USAGE, encoding="utf-8")
    return folder


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    folder = tmp_path / "Drive"
    folder.mkdir()
    monkeypatch.setattr(config_backup, "load_cloud_folder", lambda: folder)
    monkeypatch.setenv("COMPUTERNAME", "PC1")
    monkeypatch.setattr(config_backup, "record_usage", lambda name: None)  # keeps usage.jsonl as written
    return folder


@pytest.fixture
def answer(monkeypatch):
    """Set what the user types at the confirmation prompt."""
    asked = []

    def set_answer(text):
        def fake_input(prompt):
            asked.append(prompt)
            if text is None:
                raise EOFError
            return text

        monkeypatch.setattr("builtins.input", fake_input)
        return asked

    return set_answer


def run_backup_at(home, cloud, when):
    return config_backup.backup(home, cloud / "config-backup" / "PC1", now=when)


# --- backup ---------------------------------------------------------------------------


def test_backup_copies_both_files_with_a_timestamp_and_a_latest_copy(home, cloud, capsys):
    config_backup.main([])

    folder = cloud / "config-backup" / "PC1"
    names = sorted(path.name for path in folder.iterdir())
    assert len(names) == 4
    assert "BoringStuff_latest.yml" in names and "usage_latest.jsonl" in names
    stamped = [name for name in names if "latest" not in name]
    assert [name.split("_")[0] for name in stamped] == ["BoringStuff", "usage"]
    assert (folder / stamped[0]).read_text(encoding="utf-8") == CONFIG
    assert (folder / "usage_latest.jsonl").read_text(encoding="utf-8") == USAGE
    assert "Backed up BoringStuff_" in capsys.readouterr().out


def test_retention_keeps_exactly_five_timestamped_copies(home, cloud):
    start = datetime(2026, 11, 30, 3, 0, 0)
    for day in range(8):
        run_backup_at(home, cloud, start + timedelta(days=day))

    folder = cloud / "config-backup" / "PC1"
    configs = config_backup.stamped_backups(folder, "BoringStuff.yml")
    usages = config_backup.stamped_backups(folder, "usage.jsonl")
    assert list(configs) == [f"2026-12-{day:02d}_03-00-00" for day in range(3, 8)]
    assert list(usages) == list(configs)
    assert (folder / "BoringStuff_latest.yml").is_file()


def test_retention_leaves_other_files_alone(home, cloud):
    folder = cloud / "config-backup" / "PC1"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    for day in range(7):
        run_backup_at(home, cloud, datetime(2026, 11, 1 + day, 3))

    assert (folder / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_a_missing_usage_file_is_skipped(home, cloud):
    (home / "usage.jsonl").unlink()

    made = run_backup_at(home, cloud, datetime(2026, 11, 30, 3))

    assert [path.name for path in made] == ["BoringStuff_2026-11-30_03-00-00.yml"]


def test_nothing_to_back_up_without_a_config(isolated_usage_stats, cloud, capsys):
    with pytest.raises(SystemExit) as stopped:
        config_backup.main([])

    assert stopped.value.code == 1
    assert "Nothing to back up" in capsys.readouterr().out
    assert not (cloud / "config-backup").exists()


def test_every_computer_gets_its_own_folder(home, cloud, monkeypatch):
    config_backup.main([])
    monkeypatch.setenv("COMPUTERNAME", "PC2")
    config_backup.main([])

    assert sorted(path.name for path in (cloud / "config-backup").iterdir()) == ["PC1", "PC2"]


def test_a_computer_name_is_made_safe_for_a_folder(monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", 'my pc:"1"')

    assert config_backup.computer_name() == "my_pc_1_"


def test_an_inaccessible_cloud_folder_stops_the_command(home, cloud, monkeypatch, capsys):
    monkeypatch.setattr(config_backup, "load_cloud_folder", lambda: cloud / "gone")

    with pytest.raises(SystemExit) as stopped:
        config_backup.main([])

    assert stopped.value.code == 1
    assert "not accessible" in capsys.readouterr().out


def test_from_without_restore_is_an_error(home, cloud):
    with pytest.raises(SystemExit) as stopped:
        config_backup.main(["--from", "PC2"])
    assert stopped.value.code == 2


# --- list -----------------------------------------------------------------------------


def test_list_shows_computers_and_dates_newest_first(home, cloud, monkeypatch, capsys):
    run_backup_at(home, cloud, datetime(2026, 11, 29, 3))
    run_backup_at(home, cloud, datetime(2026, 11, 30, 3))
    config_backup.backup(home, cloud / "config-backup" / "PC2", now=datetime(2026, 11, 1, 21, 5))

    config_backup.main(["--list"])

    out = capsys.readouterr().out
    assert "PC1  (this computer)\n  2026-11-30 03:00:00\n  2026-11-29 03:00:00" in out
    assert "PC2\n  2026-11-01 21:05:00" in out


def test_list_without_backups(home, cloud, capsys):
    config_backup.main(["--list"])

    assert "No backups yet" in capsys.readouterr().out


# --- restore --------------------------------------------------------------------------


def test_round_trip_backup_modify_restore(home, cloud, answer, capsys):
    config_backup.main([])
    changed = "cloud:\n  folder: C:\\Elsewhere\n"
    (home / "BoringStuff.yml").write_text(changed, encoding="utf-8")
    (home / "usage.jsonl").write_text("", encoding="utf-8")
    asked = answer("y")

    config_backup.main(["--restore"])

    assert (home / "BoringStuff.yml").read_text(encoding="utf-8") == CONFIG
    assert (home / "usage.jsonl").read_text(encoding="utf-8") == USAGE
    assert (home / "BoringStuff.yml.bak").read_text(encoding="utf-8") == changed
    assert (home / "usage.jsonl.bak").read_text(encoding="utf-8") == ""
    assert len(asked) == 1
    assert user_conf.load_config(None)["summarizator"]["maxParts"] == 7
    out = capsys.readouterr().out
    assert "Restore BoringStuff.yml and usage.jsonl from PC1" in out
    assert "Restored BoringStuff.yml and usage.jsonl." in out


@pytest.mark.parametrize("typed", ["", "n", "no", None], ids=["enter", "n", "no", "no-terminal"])
def test_restore_does_nothing_without_a_yes(home, cloud, answer, typed, capsys):
    config_backup.main([])
    (home / "BoringStuff.yml").write_text("changed: 1\n", encoding="utf-8")
    answer(typed)

    config_backup.main(["--restore"])

    assert (home / "BoringStuff.yml").read_text(encoding="utf-8") == "changed: 1\n"
    assert not (home / "BoringStuff.yml.bak").exists()
    assert "Nothing restored." in capsys.readouterr().out


def test_restore_from_another_computer(home, cloud, answer, capsys):
    other = "cloud:\n  folder: D:\\Other\n"
    pc2 = cloud / "config-backup" / "PC2"
    pc2.mkdir(parents=True)
    (pc2 / "BoringStuff_2026-11-01_03-00-00.yml").write_text("old: 1\n", encoding="utf-8")
    (pc2 / "BoringStuff_2026-11-02_03-00-00.yml").write_text(other, encoding="utf-8")
    answer("yes")

    config_backup.main(["--restore", "--from", "PC2"])

    assert (home / "BoringStuff.yml").read_text(encoding="utf-8") == other
    assert (home / "usage.jsonl").read_text(encoding="utf-8") == USAGE  # PC2 had no usage backup
    out = capsys.readouterr().out
    assert "from PC2, 2026-11-02 03:00:00" in out
    assert "came from another computer" in out


def test_restore_without_a_backup_names_the_computers_that_have_one(home, cloud, monkeypatch, capsys):
    config_backup.main([])
    monkeypatch.setenv("COMPUTERNAME", "NEWPC")

    with pytest.raises(SystemExit) as stopped:
        config_backup.main(["--restore"])

    assert stopped.value.code == 1
    out = capsys.readouterr().out
    assert "No backup of NEWPC" in out
    assert "Computers with backups: PC1." in out


def test_restore_on_a_new_computer_without_a_local_config(isolated_usage_stats, cloud, answer):
    pc1 = cloud / "config-backup" / "PC1"
    pc1.mkdir(parents=True)
    (pc1 / "BoringStuff_latest.yml").write_text(CONFIG, encoding="utf-8")  # only a latest copy
    answer("y")

    config_backup.main(["--restore"])

    home = isolated_usage_stats / ".boring-stuff"
    assert (home / "BoringStuff.yml").read_text(encoding="utf-8") == CONFIG
    assert not (home / "BoringStuff.yml.bak").exists()


def test_an_unreadable_backup_is_not_restored(home, cloud, answer, capsys):
    pc1 = cloud / "config-backup" / "PC1"
    pc1.mkdir(parents=True)
    (pc1 / "BoringStuff_2026-11-02_03-00-00.yml").write_text("cloud: [unclosed\n", encoding="utf-8")
    answer("y")

    with pytest.raises(SystemExit) as stopped:
        config_backup.main(["--restore"])

    assert stopped.value.code == 1
    assert "is not a readable config" in capsys.readouterr().out
    assert (home / "BoringStuff.yml").read_text(encoding="utf-8") == CONFIG
