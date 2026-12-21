# Smoke test of the Text actions window (issue #121). Skipped where Tk
# can't open a window (e.g. a Linux CI runner without a display).

import pytest

tkinter = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

from cases.gui.text_actions.app import TextActionsApp  # noqa: E402
from cases.gui.text_actions.model import Palette  # noqa: E402
from core.text_actions import all_actions  # noqa: E402


@pytest.fixture
def open_app():
    windows = []

    def opener(text, clipboard=None):
        clipboard = clipboard if clipboard is not None else {"value": text}
        copied, recorded, images = [], [], []
        # Tcl on Windows now and then fails to read its own init.tcl when a
        # process creates several Tk windows one after another - so try
        # again before deciding there is no Tk here.
        for attempt in range(5):
            try:
                window = TextActionsApp(
                    Palette(text, all_actions()),
                    paste=lambda: clipboard["value"],
                    copy=copied.append,
                    record=recorded.append,
                    copy_image=images.append,
                )
                break
            except tkinter.TclError as error:
                if attempt == 4:
                    pytest.skip(f"can't open a Tk window here: {error}")
        window.withdraw()
        windows.append(window)
        window.images = images  # the images put in the clipboard
        return window, copied, recorded

    yield opener
    for window in windows:
        try:
            window.destroy()
        except tkinter.TclError:
            pass  # already closed by the test


def type_query(window, text):
    window.query.delete(0, "end")
    window.query.insert(0, text)
    window.filter()


def test_all_actions_are_listed_and_the_first_is_previewed(open_app):
    window, _copied, _recorded = open_app("eyJhIjoxfQ==")
    assert window.list.get(0, "end") == (
        "Decode base64",
        "Encode base64",
        "QR code from text",
        "Pretty-print JSON",
        "Minify JSON",
    )
    assert window.result.get("1.0", "end").strip() == '{"a":1}'
    assert window.apply_button.cget("state") == "normal"


def test_typing_filters_and_arrows_pick(open_app):
    window, _copied, _recorded = open_app('{"b": 2}')
    type_query(window, "json")
    assert window.list.get(0, "end") == ("Pretty-print JSON", "Minify JSON")
    window.step(1)
    assert window.selected().name == "json-minify"
    assert window.result.get("1.0", "end").strip() == '{"b":2}'


def test_enter_copies_the_result_and_records_the_command(open_app):
    window, copied, recorded = open_app('{"b": 2}')
    type_query(window, "minify")
    window.apply()
    assert copied == ['{"b":2}']
    assert recorded == ["json-pretty"]
    assert window.applied.name == "json-minify"


def test_an_error_is_shown_and_nothing_is_copied(open_app):
    window, copied, recorded = open_app("not base64!")
    assert "not valid base64" in window.result.get("1.0", "end")
    assert "can't be used" in window.status.cget("text")
    assert window.apply_button.cget("state") == "disabled"
    window.apply()
    assert copied == [] and recorded == []
    assert window.winfo_exists()


def test_no_text_in_the_clipboard(open_app):
    window, copied, _recorded = open_app("")
    assert window.list.size() == 0
    assert "has no text" in window.status.cget("text")
    window.apply()
    assert copied == []


def test_a_changed_clipboard_is_picked_up_when_the_window_is_focused(open_app):
    clipboard = {"value": "QQ=="}
    window, _copied, _recorded = open_app("QQ==", clipboard)
    assert window.result.get("1.0", "end").strip() == "A"
    clipboard["value"] = "Qg=="
    window.focused()
    assert window.result.get("1.0", "end").strip() == "B"


def test_a_qr_code_is_shown_as_an_image_and_enter_copies_the_image(open_app):
    window, copied, recorded = open_app("https://example.com")
    type_query(window, "qr")

    assert window.picture.winfo_manager() == "grid" and window.result.winfo_manager() == ""
    window.apply()

    assert copied == [] and len(window.images) == 1 and window.images[0].mode == "RGB"
    assert recorded == ["qr"]


def test_after_a_qr_code_a_text_result_is_shown_as_text_again(open_app):
    window, _copied, _recorded = open_app("https://example.com")
    type_query(window, "qr")
    type_query(window, "encode")

    assert window.result.winfo_manager() == "grid" and window.picture.winfo_manager() == ""
    assert window.result.get("1.0", "end").strip() == "aHR0cHM6Ly9leGFtcGxlLmNvbQ=="


def test_a_busy_clipboard_keeps_the_window_open_with_the_reason(open_app):
    window, _copied, recorded = open_app("https://example.com")

    def busy(image):
        raise OSError("The clipboard is in use by another program: Access is denied.")

    window.copy_image = busy
    type_query(window, "qr")
    window.apply()

    assert window.winfo_exists() and recorded == []
    assert "in use by another program" in window.status.cget("text")
