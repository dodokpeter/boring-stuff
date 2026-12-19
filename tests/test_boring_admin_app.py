# Smoke test of the Boring admin window (issue #98): it opens on a config,
# shows every section and saves an edit. Skipped where Tk can't open a window
# (e.g. a Linux CI runner without a display).

import pytest

tkinter = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

from cases.gui.boring_admin.app import AdminApp, Card  # noqa: E402
from cases.gui.boring_admin.model import ConfigModel  # noqa: E402


@pytest.fixture
def app(tmp_path):
    config = tmp_path / "BoringStuff.yml"
    config.write_text("summarizator:\n  maxParts: 80\nme:\n  name: Peter\n", encoding="utf-8")
    # Tcl on Windows now and then fails to read its own init.tcl when a
    # process creates several Tk windows one after another - so try again
    # before deciding there is no Tk here (no display, e.g. on Linux CI).
    for attempt in range(5):
        try:
            window = AdminApp(ConfigModel(config))
            break
        except tkinter.TclError as error:
            if attempt == 4:
                pytest.skip(f"can't open a Tk window here: {error}")
    window.withdraw()
    yield window
    window.destroy()


def cards(app):
    return [child for child in app.main.winfo_children() if isinstance(child, Card)]


def test_every_section_renders(app):
    for section in app.model.sections():
        app.select(section)
        app.update_idletasks()
        assert cards(app), section


def test_search_shows_matching_cards(app):
    app.search.insert(0, "maxparts")
    app.render()

    assert [card.entry.key for card in cards(app)] == ["summarizator.maxParts"]


def test_an_edit_is_saved(app):
    app.select("Summarizator")
    card = next(c for c in cards(app) if c.entry.key == "summarizator.maxParts")
    card.step(1)

    assert app.model.value("summarizator.maxParts") == 81
    app.save()
    assert "maxParts: 81" in app.model.path.read_text(encoding="utf-8")


def test_a_command_is_switched_off_with_its_switch(app):
    app.select("Commands")
    card = next(c for c in cards(app) if c.entry.key == "policy.disabled")

    assert card.switches["yt"].get() == 1
    assert card.switches["boring-admin"].cget("state") == "disabled"

    card.switches["yt"].toggle()

    assert app.model.value("policy.disabled") == ["yt"]


def test_hotkeys_are_edited_in_rows(app):
    app.select("Hotkeys")
    card = next(c for c in cards(app) if c.entry.key == "hotkeys")

    card.add_hotkey_row("clipsave", "^!s")
    card.hotkeys_changed()

    assert app.model.value("hotkeys") == {"clipsave": "^!s"}
    assert card.hotkey_rows[0][3].cget("text") == "Ctrl+Alt+S"
    assert app.model.error("hotkeys") is None

    card.add_hotkey_row("b64d", "!^S")
    card.hotkeys_changed()
    assert "used twice" in app.model.error("hotkeys")

    for record in list(card.hotkey_rows):
        card.remove_hotkey_row(record)
    assert not app.model.is_set("hotkeys")


def test_the_commands_section_shows_each_commands_hotkey(app):
    app.model.set_value("hotkeys", {"clipsave": "^!s"})
    app.select("Commands")
    card = next(c for c in cards(app) if c.entry.key == "policy.disabled")

    assert card.hotkey_tags["clipsave"].cget("text") == "Ctrl+Alt+S"
    assert card.hotkey_tags["yt"].cget("text") == ""


def test_vocabulary_languages_are_edited_in_rows(app):
    app.select("Vocabulary")
    card = next(c for c in cards(app) if c.entry.key == "vocab.languages")
    assert [(r[1].get(), r[2].get()) for r in card.language_rows] == [
        ("en", "angličtina"),
        ("de", "nemčina"),
        ("it", "taliančina"),
    ]

    card.remove_language_row(card.language_rows[0])
    card.add_language_row("fr", "francúzština")
    card.languages_changed()

    assert app.model.value("vocab.languages") == {"de": "nemčina", "it": "taliančina", "fr": "francúzština"}
    assert app.model.error("vocab.languages") is None
    app.save()
    assert "fr: francúzština" in app.model.path.read_text(encoding="utf-8")

    card = next(c for c in cards(app) if c.entry.key == "vocab.languages")  # saving rebuilt the cards
    card.add_language_row("French", "x")
    card.languages_changed()
    assert "language code" in app.model.error("vocab.languages")


def test_vocabulary_levels_are_edited_in_rows(app):
    app.select("Vocabulary")
    card = next(c for c in cards(app) if c.entry.key == "vocab.levels")
    assert card.level_rows == []  # the default: B1 in every language

    card.add_level_row("de", "B1")
    card.add_level_row("it", "a2")
    card.levels_changed()
    assert app.model.value("vocab.levels") == {"de": "B1", "it": "A2"}
    assert app.model.error("vocab.levels") is None
    app.save()
    assert "de: B1" in app.model.path.read_text(encoding="utf-8")

    card = next(c for c in cards(app) if c.entry.key == "vocab.levels")  # saving rebuilt the cards
    assert [(r[1].get(), r[2].get()) for r in card.level_rows] == [("de", "B1"), ("it", "A2")]
    card.add_level_row("fr", "D1")
    card.levels_changed()
    assert "not a level" in app.model.error("vocab.levels")

    for record in list(card.level_rows):
        card.remove_level_row(record)
    assert not app.model.is_set("vocab.levels")


def test_two_rows_for_one_command_block_saving(app):
    app.select("Hotkeys")
    card = next(c for c in cards(app) if c.entry.key == "hotkeys")

    card.add_hotkey_row("clipsave", "^!s")
    card.add_hotkey_row("clipsave", "^!c")
    card.hotkeys_changed()

    assert "same command: clipsave" in app.model.error("hotkeys")
    assert app.save_button.cget("state") == "disabled"

    card.remove_hotkey_row(card.hotkey_rows[1])
    assert app.model.error("hotkeys") is None
    assert app.save_button.cget("state") == "normal"


def test_repeated_rows_survive_another_section_and_a_search(app):
    app.model.set_value("hotkeys", {"clipsave": "^!s"})
    app.select("Hotkeys")
    card = next(c for c in cards(app) if c.entry.key == "hotkeys")
    card.add_hotkey_row("clipsave", "^!c")
    card.hotkeys_changed()

    app.select("Vocabulary")
    app.select("Hotkeys")

    card = next(c for c in cards(app) if c.entry.key == "hotkeys")
    assert [(r[1].get(), r[2].get()) for r in card.hotkey_rows] == [("clipsave", "^!s"), ("clipsave", "^!c")]
    assert "same command: clipsave" in app.model.error("hotkeys")
    assert app.save_button.cget("state") == "disabled"

    card.remove_hotkey_row(card.hotkey_rows[1])
    app.select("Vocabulary")
    app.select("Hotkeys")
    card = next(c for c in cards(app) if c.entry.key == "hotkeys")
    assert [(r[1].get(), r[2].get()) for r in card.hotkey_rows] == [("clipsave", "^!s")]


@pytest.mark.parametrize(
    ("section", "key", "editor"),
    [("Vocabulary", "vocab.languages", "language"), ("Vocabulary", "vocab.levels", "level")],
)
def test_two_rows_for_one_language_block_saving(app, section, key, editor):
    app.select(section)
    card = next(c for c in cards(app) if c.entry.key == key)
    add = getattr(card, f"add_{editor}_row")

    add("fr", "francúzština" if editor == "language" else "B1")
    add("fr", "French" if editor == "language" else "A2")
    getattr(card, f"{editor}s_changed")()

    assert "same language code: fr" in app.model.error(key)
    assert app.save_button.cget("state") == "disabled"


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("Vocabulary", "vocab.languages", ["en", "de", "fr"]),
        ("Vocabulary", "vocab.levels", ["B1"]),
        ("Hotkeys", "hotkeys", ["clipsave"]),
    ],
)
def test_a_row_editor_shows_a_value_that_is_not_a_mapping_as_an_error(app, section, key, value):
    app.model.set_value(key, value)
    app.select(section)
    app.update_idletasks()

    assert any(c.entry.key == key for c in cards(app))
    assert app.model.error(key)
