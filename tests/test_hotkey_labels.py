# A command's hotkey shown next to its name in the menus (issue #112).

import pytest

from core.hotkey_labels import SCRIPT_NAME, active_hotkeys, configured_hotkeys, hotkey_label, in_parentheses


def write_config(home, text):
    folder = home / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    ("hotkeys", "expected"),
    [
        ({"clipsave": "^!s"}, "Ctrl+Alt+S"),
        ({"clipsave": "#+F5"}, "Shift+Win+F5"),
        ({"clipsave": "^!Esc"}, "Ctrl+Alt+Escape"),
        ({"clipsave": "^!PgDn"}, "Ctrl+Alt+Pgdn"),
        ({"b64d": "^!d"}, None),
        ({"clipsave": "Ctrl+S"}, None),
        ({"clipsave": ""}, None),
        ({}, None),
    ],
)
def test_hotkey_label(hotkeys, expected):
    assert hotkey_label("clipsave", hotkeys) == expected


@pytest.mark.parametrize(
    ("label", "hotkey", "expected"),
    [
        ("Boring admin", "Ctrl+Alt+B", "Boring admin (Ctrl+Alt+B)"),
        ("Decode base64 (b64d)", "Ctrl+Alt+D", "Decode base64 (b64d, Ctrl+Alt+D)"),
        ("Make a zip version", None, "Make a zip version"),
    ],
)
def test_in_parentheses(label, hotkey, expected):
    assert in_parentheses(label, hotkey) == expected


def test_no_config_no_hotkeys(tmp_path):
    assert configured_hotkeys() == {}
    assert not (tmp_path / ".boring-stuff" / "BoringStuff.yml").exists()  # not created


def test_configured_hotkeys(tmp_path):
    write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')

    assert configured_hotkeys() == {"clipsave": "^!s"}


@pytest.mark.parametrize("text", ["hotkeys: [clipsave]\n", "hotkeys: {: [\n"])
def test_a_broken_hotkeys_setting_is_no_hotkeys(tmp_path, text):
    write_config(tmp_path, text)

    assert configured_hotkeys() == {}


def test_menus_show_hotkeys_only_once_they_are_set_up(tmp_path):
    folder = write_config(tmp_path, 'hotkeys:\n  clipsave: "^!s"\n')
    assert active_hotkeys() == {}

    (folder / SCRIPT_NAME).write_text("; script", encoding="utf-8")

    assert active_hotkeys() == {"clipsave": "^!s"}
