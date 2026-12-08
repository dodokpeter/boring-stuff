# Smoke test of the translate window (issue #125), with a fake translator.
# Skipped where Tk can't open a window (e.g. a Linux CI runner without a display).

import pytest

tkinter = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

from cases.vocab.translate import TranslateApp, word_text  # noqa: E402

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

    def opener(text, result):
        added, opened = [], []
        for attempt in range(5):
            try:
                window = TranslateApp(
                    text,
                    translate=lambda _text: result,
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
    window, added, _opened = open_app(
        "table", {"language": "other", "kind": "word", "translation": "stôl", "words": []}
    )
    assert "can't be added" in window.status.cget("text")
    window.add_current()
    assert added == []


def test_the_word_card_text():
    assert word_text(TISCH) == "stôl\nDer Tisch.  -  Stôl."
