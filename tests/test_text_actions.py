# Text actions (issue #121): the registry, and that each action gives the
# same result as its command on the clipboard.

import pytest

from core import policy, text_actions
from core.text_actions import TextActionError


def actions():
    return {action.name: action for action in text_actions.all_actions()}


def test_every_action_has_a_unique_name_and_an_installed_command():
    listed = text_actions.all_actions()
    assert len({action.name for action in listed}) == len(listed)
    installed = policy.installed_commands()
    assert all(action.command in installed for action in listed)


def test_base64_round_trip():
    encoded = actions()["b64e"].run("Ahoj, svet!").text
    assert encoded == "QWhvaiwgc3ZldCE="
    assert actions()["b64d"].run("QWhv\naiwg c3ZldCE=").text == "Ahoj, svet!"


def test_invalid_base64_is_an_error():
    with pytest.raises(TextActionError, match="not valid base64"):
        actions()["b64d"].run("not base64!")


def test_json_pretty_and_minify():
    assert actions()["json-pretty"].run('{"b":2,"a":1}').text == '{\n  "b": 2,\n  "a": 1\n}'
    result = actions()["json-minify"].run('{\n  "b": 2,\n  "a": 1\n}')
    assert result.text == '{"b":2,"a":1}'
    assert result.notes == ()


def test_repaired_json_says_what_was_repaired():
    result = actions()["json-pretty"].run('{"a": 1,}')
    assert result.text == '{\n  "a": 1\n}'
    assert result.notes


def test_a_repeated_json_key_is_a_warning_not_a_repair():
    result = actions()["json-minify"].run('{"a": 1, "a": 2}')
    assert result.text == '{"a":1,"a":2}'
    assert result.notes == ()
    assert result.warnings == ('the key "a" is used more than once in one object - every one is kept',)


def test_invalid_json_is_an_error_with_the_explanation():
    with pytest.raises(TextActionError, match="does not contain valid JSON"):
        actions()["json-minify"].run("not json at all")


def test_an_action_of_a_switched_off_command_is_not_available(monkeypatch):
    monkeypatch.setattr(policy, "disabled_commands", lambda: {"json-pretty"})
    names = [action.name for action in text_actions.available_actions()]
    assert names == ["b64d", "b64e", "qr"]


def test_the_qr_action_gives_an_image_and_no_text():
    result = actions()["qr"].run("https://example.com")
    assert result.text == "" and result.image.mode == "RGB"
    assert actions()["qr"].command == "qr"


def test_the_qr_action_of_a_text_too_long_is_an_error():
    with pytest.raises(TextActionError, match="too long for a QR code"):
        actions()["qr"].run("x" * 5000)
