import pytest

from cases.devs import json_pretty


@pytest.fixture
def clipboard(monkeypatch):
    state = {"value": ""}
    monkeypatch.setattr(json_pretty.pyperclip, "paste", lambda: state["value"])
    monkeypatch.setattr(json_pretty.pyperclip, "copy", lambda text: state.__setitem__("value", text))
    return state


def test_pretty_prints_by_default(clipboard):
    clipboard["value"] = '{"b":2,"a":1}'

    json_pretty.main([])

    assert clipboard["value"] == '{\n  "b": 2,\n  "a": 1\n}'


def test_minify_flag_strips_whitespace(clipboard):
    clipboard["value"] = '{\n  "b": 2,\n  "a": 1\n}'

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"b":2,"a":1}'


def test_rejects_invalid_json(clipboard):
    clipboard["value"] = "this is not json"

    with pytest.raises(SystemExit):
        json_pretty.main([])

    # clipboard is left untouched on failure
    assert clipboard["value"] == "this is not json"


def test_exits_on_empty_clipboard(clipboard):
    clipboard["value"] = ""

    with pytest.raises(SystemExit):
        json_pretty.main([])


def test_round_trips_pretty_then_minify(clipboard):
    clipboard["value"] = "[1, 2, 3]"

    json_pretty.main([])
    assert clipboard["value"] == "[\n  1,\n  2,\n  3\n]"

    json_pretty.main(["-m"])
    assert clipboard["value"] == "[1,2,3]"


# --- error messages (issue #93) -------------------------------------------------

JIRA = (
    '{{\r\n\r\n{ "lastSeenAt": "2026-12-04T09:41:12Z", "platforms": [ \\{ "platform": "IOS" }\r\n'
    '\r\n,\r\n{ "platform": "ANDROID" }\r\n]\r\n}}}'
)


def fail(clipboard, capsys, text):
    # --strict: these test the explanation, not the repairs (issue #95)
    clipboard["value"] = text
    with pytest.raises(SystemExit) as exc_info:
        json_pretty.main(["--strict"])
    assert exc_info.value.code != 0
    assert clipboard["value"] == text  # untouched
    return capsys.readouterr().out


def test_invalid_json_starts_with_an_upper_case_error(clipboard, capsys):
    out = fail(clipboard, capsys, "this is not json")

    assert out.startswith("ERROR: The clipboard does not contain valid JSON - nothing was changed.")


def test_empty_clipboard_is_an_upper_case_error(clipboard, capsys):
    out = fail(clipboard, capsys, "  \n")

    assert out.startswith("ERROR: The clipboard is empty")


def test_location_is_shown_with_a_marker(clipboard, capsys):
    out = fail(clipboard, capsys, '{\n  "a": 1,\n  "b" 2\n}')

    assert "Line 3, column 7: Expecting ':' delimiter" in out
    assert '\n    "b" 2\n        ^' in out


def test_a_long_line_is_shortened_around_the_position(clipboard, capsys):
    text = '{"a": "' + "x" * 200 + '" "b": "' + "y" * 200 + '"}'

    out = fail(clipboard, capsys, text)

    shown, marker = out.split("\n")[3:5]
    assert shown.startswith("  ...") and shown.endswith("...")
    assert len(shown) < 100
    # the marker points at "b", right after the gap where ',' is missing
    assert shown[marker.index("^") - 2 : marker.index("^") + 1] == '" "'


def test_jira_markup_is_recognized(clipboard, capsys):
    out = fail(clipboard, capsys, JIRA)

    assert "Line 1, column 2" in out
    assert "Jira/Confluence markup" in out


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("{'a': 1}", "Single quotes"),
        ('{"a": [1, 2,]}', "trailing comma"),
        ('{\n  // note\n  "a": 1\n}', "comments"),
        ('{"a": 1 /* x */}', "comments"),
        ("{a: 1}", "not in quotes"),
        ('{"a": True}', "Python values"),
        ('{"a": 1}\n{"b": 2}', "more text after the first complete JSON value"),
        ('Response: {"a": 1}', "doesn't start like JSON"),
    ],
)
def test_common_causes_get_a_hint(clipboard, capsys, text, hint):
    out = fail(clipboard, capsys, text)

    assert "Likely cause" in out
    assert hint in out


def test_no_hint_when_no_known_cause(clipboard, capsys):
    out = fail(clipboard, capsys, '{"a": 1')

    assert "Likely cause" not in out


def test_a_url_in_a_string_is_not_taken_for_a_comment(clipboard, capsys):
    out = fail(clipboard, capsys, '{"url": "https://example.com"')

    assert "comments" not in out


def test_minify_reports_errors_the_same_way(clipboard, capsys):
    clipboard["value"] = "{'a': 1}"

    with pytest.raises(SystemExit):
        json_pretty.main(["-m", "--strict"])

    out = capsys.readouterr().out
    assert out.startswith("ERROR:") and "Single quotes" in out
