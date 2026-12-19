# Smoke test of the translate window (issue #125), with a fake translator.
# Skipped where Tk can't open a window (e.g. a Linux CI runner without a display).

import pytest

tkinter = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

from cases.vocab.translate import TranslateApp, word_details, word_text  # noqa: E402

TISCH = {
    "language": "de",
    "base": "Tisch",
    "article": "der",
    "meanings": ["stôl"],
    "example": "Der Tisch.",
    "example_sk": "Stôl.",
}
SENTENCE = {
    "language": "it",
    "kind": "sentence",
    "translation": "Obsluha bola pomalá.",
    "words": [
        {"language": "it", "base": "servizio", "article": "il"},
        {"language": "it", "base": "lento", "article": ""},
    ],
}


@pytest.fixture
def open_app():
    windows = []

    def opener(text, result, translate=None):
        added, opened = [], []
        for attempt in range(5):
            try:
                window = TranslateApp(
                    text,
                    translate=translate or (lambda _text, language=None: result),
                    add=lambda word: added.append(word) or True,
                    open_url=opened.append,
                )
                break
            except tkinter.TclError as error:
                if attempt == 4:
                    pytest.skip(f"can't open a Tk window here: {error}")
        window.withdraw()
        windows.append(window)
        window.show(result)
        return window, added, opened

    yield opener
    for window in windows:
        try:
            window.destroy()
        except tkinter.TclError:
            pass


def test_a_word_is_added_with_enter_and_looked_up_with_b(open_app):
    window, added, opened = open_app(
        "Tisch", {"language": "de", "kind": "word", "translation": "stôl", "words": [TISCH]}
    )
    assert window.add_button.cget("state") == "normal"
    window.open_dictionary()
    assert opened == ["https://www.dict.cc/?s=Tisch"]
    window.add_current()
    window.add_current()  # once only
    assert added == [TISCH]
    assert "Added" in window.status.cget("text")


def test_a_sentence_shows_its_translation_and_words_to_pick(open_app):
    window, added, _opened = open_app("Il servizio era lento.", SENTENCE)
    assert "Obsluha bola pomalá." in window.translation.cget("text")
    assert len(window.cards) == 2
    window.select(1)
    window.add_current()
    assert [word["base"] for word in added] == ["lento"]
    assert window.winfo_exists()  # a sentence stays open for more words


def test_an_error_is_shown(open_app):
    window, added, _opened = open_app("Tisch", {"error": "The Claude call failed: offline"})
    assert "offline" in window.status.cget("text")
    window.add_current()
    assert added == []


def test_another_language_cant_be_added(open_app):
    table = {**TISCH, "language": "other", "base": "table", "article": ""}
    window, added, _opened = open_app(
        "table", {"language": "other", "kind": "word", "translation": "stôl", "words": [table]}
    )
    assert "pick its language" in window.status.cget("text")
    assert window.language_menu.get() == "Pick the language"
    window.add_current()  # what Enter does, although the Add button is off
    assert added == []


def wait_for(window, done):
    import time

    deadline = time.monotonic() + 5
    while not done():
        assert time.monotonic() < deadline, "the window never showed the answer"
        window.update()
        time.sleep(0.02)


def test_a_corrected_language_translates_again_in_it(open_app):
    asked = []
    english = {"language": "en", "kind": "word", "translation": "", "words": [{**TISCH, "language": "en"}]}
    german = {"language": "de", "kind": "word", "translation": "", "words": [TISCH]}

    def translate(_text, language=None):
        asked.append(language)
        return german if language == "de" else english

    window, added, _opened = open_app("Tisch", english, translate)
    assert window.language_menu.get() == "angličtina"

    window.language_picked("nemčina")
    assert window.translation.cget("text") == "Translating as nemčina ..."
    assert window.cards == [] and window.add_button.cget("state") == "disabled"
    wait_for(window, lambda: window.result is not None)

    assert asked == ["de"]
    assert window.language_menu.get() == "nemčina"
    assert len(window.cards) == 1
    window.add_current()
    assert added[0]["language"] == "de"


def test_picking_the_shown_language_again_does_nothing(open_app):
    asked = []
    result = {"language": "de", "kind": "word", "translation": "", "words": [TISCH]}
    window, _added, _opened = open_app("Tisch", result, lambda _t, language=None: asked.append(language) or result)
    window.language_picked("nemčina")
    assert asked == [] and len(window.cards) == 1


def test_the_word_card_text():
    assert word_text(TISCH) == "stôl\nDer Tisch.  -  Stôl."
    from_sentence = {**TISCH, "context": "Der Tisch ist alt.", "context_sk": "Stôl je starý."}
    assert word_text(from_sentence) == "stôl\nDer Tisch ist alt.  -  Stôl je starý.\nDer Tisch.  -  Stôl."


def test_the_card_shows_the_level_first():
    word = {**TISCH, "level": "A1", "part_of_speech": "podstatné meno", "plural": "die Tische"}
    assert word_details(word) == "A1, podstatné meno, pl. die Tische"
    assert word_details(TISCH) == ""


@pytest.mark.parametrize(("copied", "sent"), [(True, "Tisch"), (False, "")])
def test_main_sends_only_the_highlighted_text_never_the_clipboard(monkeypatch, copied, sent):
    from cases.vocab import translate

    started = []

    class FakeApp:
        def __init__(self, text, position=None):
            started.append(text)

        def start(self):
            pass

        def mainloop(self):
            pass

    monkeypatch.setattr(translate.selection, "highlighted_text", lambda: ("Tisch", copied))
    monkeypatch.setattr(translate, "TranslateApp", FakeApp)
    monkeypatch.setattr(translate, "ensure_allowed", lambda *a, **k: None)
    monkeypatch.setattr(translate, "record_usage", lambda name: None)
    monkeypatch.setattr(translate.single_instance, "set_app_id", lambda app_id: None)
    monkeypatch.setattr(translate.ctk, "set_appearance_mode", lambda mode: None)
    monkeypatch.setattr(translate, "mouse_position", lambda: None)
    monkeypatch.setattr(translate.sys, "platform", "win32")

    translate.main([])

    assert started == [sent]


def test_main_elsewhere_than_on_windows_says_it_works_only_there(monkeypatch):
    from cases.vocab import translate

    shown = []
    monkeypatch.setattr(translate.sys, "platform", "linux")
    monkeypatch.setattr(translate, "ensure_allowed", lambda *a, **k: None)
    monkeypatch.setattr(translate.messagebox, "showerror", lambda title, text: shown.append(text))
    monkeypatch.setattr(translate.selection, "highlighted_text", lambda: pytest.fail("nothing may be read"))

    with pytest.raises(SystemExit):
        translate.main([])

    assert "only on Windows" in shown[0]
