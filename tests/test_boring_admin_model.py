# Boring admin's model (issue #98): what the window shows and how a save
# writes the YAML - values, defaults, notes (YAML comments), the .bak backup
# and a file changed by another program. The window itself is only smoke
# tested (tests/test_boring_admin_app.py).

import pytest

from cases.gui.boring_admin.model import (
    OTHER,
    ConfigModel,
    ExternalChangeError,
    InvalidValuesError,
    read_notes,
    repeated_rows,
)

CONFIG = """\
# This is config file: BoringStuff.yml
app: boring-stuff
summarizator:
  # Slovak for work
  language: slovak
  maxParts: 80   # bigger books
me:
  name: Peter
  tags:
  - a
  - b
hotkeys:
  clipsave: ^!s
"""


@pytest.fixture
def path(tmp_path):
    config = tmp_path / "BoringStuff.yml"
    config.write_text(CONFIG, encoding="utf-8")
    return config


@pytest.fixture
def model(path):
    return ConfigModel(path)


def saved(model):
    model.save()
    return model.path.read_text(encoding="utf-8")


# --- entries and sections ------------------------------------------------------------


def test_every_registry_setting_has_an_entry_and_unknown_keys_go_to_other(model):
    keys = {entry.key for entry in model.entries}

    assert {"cloud.folder", "summarizator.maxParts", "hotkeys"} <= keys
    assert [e.key for e in model.section_entries(OTHER)] == ["app", "me.name", "me.tags"]
    assert model.sections()[0] == "Cloud"
    assert model.sections()[-1] == OTHER


def test_other_keys_are_not_registered_and_lists_are_readonly(model):
    assert not model.entry("me.name").registered
    assert model.entry("me.tags").type == "readonly"
    with pytest.raises(ValueError, match="edit the YAML file"):
        model.set_text("me.tags", "x")
    with pytest.raises(ValueError, match="Only registry settings"):
        model.reset("me.name")


def test_no_other_section_without_unknown_keys(tmp_path):
    config = tmp_path / "c.yml"
    config.write_text("summarizator:\n  maxParts: 3\n", encoding="utf-8")

    assert OTHER not in ConfigModel(config).sections()


def test_search_matches_label_key_and_description(model):
    assert [e.key for e in model.search("maxparts")] == ["summarizator.maxParts"]
    assert "batch.scheduleTime" in [e.key for e in model.search("task scheduler")]
    assert model.search("no such thing") == []


# --- values --------------------------------------------------------------------------


def test_values_and_defaults(model):
    assert model.value("summarizator.maxParts") == 80
    assert model.is_set("summarizator.language")
    assert not model.is_set("daterename.format")
    assert model.value("daterename.format") == "%Y-%m-%d_%H-%M-%S"
    assert model.value("me.name") == "Peter"


def test_a_number_is_converted_and_checked(model):
    model.set_text("summarizator.maxParts", " 120 ")
    assert model.value("summarizator.maxParts") == 120
    assert model.error("summarizator.maxParts") is None

    model.set_text("summarizator.maxParts", "lots")
    assert "not a positive whole number" in model.error("summarizator.maxParts")
    assert model.section_state("Summarizator") == "invalid"


def test_an_invalid_change_blocks_saving(model, path):
    model.set_text("summarizator.maxParts", "0")

    with pytest.raises(InvalidValuesError):
        model.save()
    assert path.read_text(encoding="utf-8") == CONFIG


def test_repeated_rows_names_each_repeated_key_once():
    assert repeated_rows(["clipsave", "yt"], "command") is None
    message = repeated_rows(["clipsave", "yt", "clipsave", "clipsave", ""], "command")
    assert message == "Two rows have the same command: clipsave - keep one row each."
    assert "(empty)" in repeated_rows(["", ""], "language code")


def test_a_row_problem_is_shown_and_blocks_saving(model, path):
    model.set_value("hotkeys", {"clipsave": "^!c"})
    model.set_row_problem("hotkeys", repeated_rows(["clipsave", "clipsave"], "command"))

    assert "clipsave" in model.error("hotkeys")
    assert "hotkeys" in model.errors()
    with pytest.raises(InvalidValuesError):
        model.save()
    assert path.read_text(encoding="utf-8") == CONFIG

    model.set_row_problem("hotkeys", None)
    assert model.error("hotkeys") is None


def test_the_rows_are_kept_with_their_problem(model):
    rows = [("clipsave", "^!s"), ("clipsave", "^!c")]
    model.set_row_problem("hotkeys", repeated_rows(["clipsave", "clipsave"], "command"), rows)

    assert model.problem_rows["hotkeys"] == rows

    model.set_row_problem("hotkeys", None)
    assert "hotkeys" not in model.problem_rows


def test_a_row_problem_blocks_saving_even_when_the_value_is_unchanged(model):
    model.set_row_problem("vocab.languages", "Two rows have the same language code: en - keep one row each.")

    assert "vocab.languages" in model.errors()


def test_reset_clears_a_row_problem(model):
    model.set_value("hotkeys", {"clipsave": "^!c"})
    model.set_row_problem("hotkeys", "x")

    model.reset("hotkeys")

    assert model.error("hotkeys") is None
    assert "hotkeys" not in model.problem_rows


def test_an_unset_required_key_is_shown_but_does_not_block_other_changes(model):
    assert model.error("cloud.folder") == "Required - not set yet."
    assert model.errors() == {}

    model.set_text("me.name", "Dodo")
    assert "name: Dodo" in saved(model)


def test_changes_are_tracked(model):
    assert not model.dirty
    assert model.section_state("Summarizator") is None

    model.set_text("summarizator.language", "german")

    assert model.dirty
    assert model.changed_keys() == ["summarizator.language"]
    assert model.section_state("Summarizator") == "changed"

    model.set_text("summarizator.language", "slovak")
    assert not model.dirty


# --- saving --------------------------------------------------------------------------


def test_saving_changes_only_the_edited_value_and_keeps_comments(model):
    model.set_text("summarizator.maxParts", "90")

    assert saved(model) == CONFIG.replace("maxParts: 80", "maxParts: 90")


def test_an_unchanged_save_writes_the_file_back_byte_identical(model):
    assert saved(model) == CONFIG


def test_a_new_key_is_added_under_its_section(model):
    model.set_text("daterename.format", "%Y%m%d")

    text = saved(model)
    assert "daterename:\n  format: '%Y%m%d'\n" in text or 'daterename:\n  format: "%Y%m%d"\n' in text
    assert model.value("daterename.format") == "%Y%m%d"


def test_reset_removes_the_key_its_note_and_an_emptied_section(model):
    model.reset("summarizator.language")
    model.reset("summarizator.maxParts")

    text = saved(model)
    assert "summarizator" not in text
    assert "Slovak for work" not in text
    assert "bigger books" not in text
    assert model.value("summarizator.language") == "document"


def test_the_previous_file_is_kept_as_bak(model, path):
    model.set_text("me.name", "Dodo")
    model.save()
    model.set_text("me.name", "Pepo")
    model.save()

    backup = path.with_name("BoringStuff.yml.bak")
    assert "name: Dodo" in backup.read_text(encoding="utf-8")
    assert sorted(p.name for p in path.parent.iterdir()) == ["BoringStuff.yml", "BoringStuff.yml.bak"]


def test_a_file_changed_by_another_program_is_not_overwritten_silently(model, path):
    path.write_text(CONFIG + "extra: 1\n", encoding="utf-8")
    model.set_text("me.name", "Dodo")

    assert model.changed_on_disk()
    with pytest.raises(ExternalChangeError):
        model.save()

    model.save(overwrite=True)
    text = path.read_text(encoding="utf-8")
    assert "name: Dodo" in text
    assert "extra" not in text


# --- notes ---------------------------------------------------------------------------


def test_notes_above_and_at_the_end_of_the_line(model):
    assert model.note("summarizator.language") == "Slovak for work"
    assert model.note("summarizator.maxParts") == "bigger books"
    assert model.note("me.name") == ""


def test_an_edited_note_is_written_above_the_key(model):
    model.set_note("summarizator.maxParts", "for long books\nsee issue 82")

    text = saved(model)
    assert "  # for long books\n  # see issue 82\n  maxParts: 80\n" in text
    assert "bigger books" not in text
    assert model.note("summarizator.maxParts") == "for long books\nsee issue 82"


def test_a_new_note_on_a_top_level_key(model):
    model.set_note("app", "the app's name")

    assert "# the app's name\napp: boring-stuff\n" in saved(model)


def test_notes_survive_a_change_elsewhere(model):
    model.set_text("me.name", "Dodo")

    text = saved(model)
    assert "  # Slovak for work\n  language: slovak\n" in text
    assert "maxParts: 80   # bigger books" in text


def test_a_note_needs_the_key_in_the_file(model):
    with pytest.raises(ValueError, match="set a value before adding a note"):
        model.set_note("daterename.format", "x")


def test_a_note_change_counts_as_a_change(model):
    model.set_note("summarizator.language", "Slovak for work")
    assert not model.dirty

    model.set_note("summarizator.language", "Slovak at home")
    assert model.changed_keys() == ["summarizator.language"]


def test_a_hash_inside_quotes_is_not_a_note():
    notes = read_notes("a: 'x # y'\nb: \"p # q\"  # real\n")

    assert notes[("a",)].text == ""
    assert notes[("b",)].text == "real"


# --- commands switched off (issue #103) ----------------------------------------------


def test_every_command_is_allowed_by_default(model):
    assert model.value("policy.disabled") == ()
    assert not model.is_set("policy.disabled")
    assert model.entry("policy.disabled").section == "Commands"


def test_switching_commands_off_and_on(model):
    model.set_command_allowed("yt", False)
    model.set_command_allowed("summarizator", False)

    text = saved(model)
    assert "policy:\n  disabled:\n  - summarizator\n  - yt\n" in text

    model.set_command_allowed("yt", True)
    assert "  - yt" not in saved(model)

    model.set_command_allowed("summarizator", True)
    assert "policy" not in saved(model)  # nothing switched off - the key leaves the file


def test_boring_admin_can_not_be_switched_off(model):
    model.set_command_allowed("boring-admin", False)

    assert "can't be switched off" in model.error("policy.disabled")
    with pytest.raises(InvalidValuesError):
        model.save()
