# The Text actions palette's logic, without its window (issue #121).

from cases.gui.text_actions.model import Palette, shorten
from core.text_actions import Result, TextAction, TextActionError, all_actions


def palette(text="eyJhIjoxfQ=="):
    return Palette(text, all_actions())


def names(actions):
    return [action.name for action in actions]


def test_typing_filters_by_every_word_in_title_or_name():
    assert names(palette().matching("")) == ["b64d", "b64e", "qr", "json-pretty", "json-minify"]
    assert names(palette().matching("json")) == ["json-pretty", "json-minify"]
    assert names(palette().matching("MIN js")) == ["json-minify"]
    assert names(palette().matching("b64d")) == ["b64d"]
    assert palette().matching("nothing like it") == []


def test_an_image_result_is_carried_to_the_preview():
    image = object()
    action = TextAction("pic", "Picture", "pic", lambda text: Result("", image=image))
    preview = Palette("abc", [action]).preview(action)
    assert preview.image is image and preview.text == "" and preview.error is None


def test_the_qr_preview_is_an_image():
    pal = palette("https://example.com")
    [qr] = pal.matching("qr")
    assert pal.preview(qr).image.size[0] > 200


def test_no_text_means_no_actions():
    assert not palette("").has_text
    assert palette("").matching("") == []
    assert palette(None).matching("") == []


def test_a_preview_has_the_result_or_the_error():
    pal = palette()
    decode, *_rest, minify = pal.matching("")
    assert pal.preview(decode).text == '{"a":1}'
    error = pal.preview(minify)
    assert error.text is None
    assert "does not contain valid JSON" in error.error


def test_a_preview_is_worked_out_once_until_the_text_changes():
    calls = []

    def run(text):
        calls.append(text)
        if text == "bad":
            raise TextActionError("bad text")
        return Result(text.upper(), notes=("note",), warnings=("look",))

    action = TextAction("up", "Upper", "noop", run)
    pal = Palette("abc", [action])
    assert pal.preview(action).text == "ABC"
    assert pal.preview(action).notes == ("note",)
    assert pal.preview(action).warnings == ("look",)
    assert calls == ["abc"]

    pal.set_text("bad")
    assert pal.preview(action).error == "bad text"
    assert calls == ["abc", "bad"]


def test_long_text_is_shortened_for_showing():
    assert shorten("short") == "short"
    shown = shorten("x" * 12_000, limit=10)
    assert shown.startswith("x" * 10 + "\n")
    assert shown.endswith("(11,990 more characters)")
