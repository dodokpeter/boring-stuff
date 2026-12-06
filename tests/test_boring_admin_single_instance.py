# Boring admin opens one window at a time (issue #99): a second start finds
# the mutex taken and focuses the open window instead.

import uuid

import pytest

pytest.importorskip("win32event")

from cases.gui.boring_admin import app, single_instance  # noqa: E402


def test_the_first_start_takes_the_mutex_and_the_second_finds_it():
    name = f"Local\\BoringStuff.Test.{uuid.uuid4()}"

    assert single_instance.already_running(name) is False
    assert single_instance.already_running(name) is True


def test_no_window_to_focus():
    assert single_instance.find_window(f"Boring admin - {uuid.uuid4()}") is None
    assert single_instance.focus_window(f"Boring admin - {uuid.uuid4()}") is False


def test_a_second_start_focuses_the_open_window_and_opens_none(monkeypatch):
    calls = []
    monkeypatch.setattr(app, "record_usage", lambda name: calls.append(("usage", name)))
    monkeypatch.setattr(single_instance, "already_running", lambda: True)
    monkeypatch.setattr(single_instance, "focus_window", lambda: calls.append(("focus",)))
    monkeypatch.setattr(app, "AdminApp", lambda model: pytest.fail("a second window was opened"))

    app.main([])

    assert calls == [("usage", "boring-admin"), ("focus",)]


def test_the_open_window_is_found_by_its_title():
    tkinter = pytest.importorskip("tkinter")
    for attempt in range(5):  # Tcl on Windows now and then can't read init.tcl
        try:
            root = tkinter.Tk()
            break
        except tkinter.TclError as error:
            if attempt == 4:
                pytest.skip(f"can't open a Tk window here: {error}")
    title = f"Boring admin - {uuid.uuid4()}.yml"
    root.title(title)
    root.update()
    try:
        assert single_instance.find_window(title) is not None
    finally:
        root.destroy()
