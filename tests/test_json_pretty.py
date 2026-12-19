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


# --- nothing in the data is changed (issue #149) ------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '{"x":1e400}',
        '{"x":12345678901234567.89}',
        '{"x":[1.0e2,0.10,-0.0,1E-7,3,-12345678901234567890123]}',
    ],
)
def test_numbers_are_kept_as_written(text):
    assert json_pretty.format_json(text, minify=True) == (text, (), ())


def test_numbers_are_kept_when_pretty_printed():
    formatted, _notes, _warnings = json_pretty.format_json('{"a": {"b": [1.50, 2e5]}}')

    assert formatted == '{\n  "a": {\n    "b": [\n      1.50,\n      2e5\n    ]\n  }\n}'


def test_a_string_that_looks_like_a_kept_number_stays_a_string():
    assert json_pretty.format_json('{"a": "number-x-0", "b": 1.5}', minify=True)[0] == '{"a":"number-x-0","b":1.5}'


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_are_errors(clipboard, capsys, value):
    clipboard["value"] = f'{{"a": {value}}}'

    with pytest.raises(SystemExit) as exc_info:
        json_pretty.main([])

    assert exc_info.value.code != 0
    assert clipboard["value"] == f'{{"a": {value}}}'
    out = capsys.readouterr().out
    assert out.startswith("ERROR: The clipboard does not contain valid JSON")
    assert f"{value} is not a JSON value" in out


def test_nan_in_text_that_needed_a_repair_is_an_error():
    with pytest.raises(json_pretty.TextActionError, match="NaN is not a JSON value"):
        json_pretty.format_json("{'a': NaN,}")


def test_a_repeated_key_is_kept_and_noted(clipboard, capsys):
    clipboard["value"] = '{"id": 1, "name": "a", "id": 2, "more": {"x": 1, "x": 1}}'

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"id":1,"name":"a","id":2,"more":{"x":1,"x":1}}'
    out = capsys.readouterr().out
    assert 'NOTE: the key "id" is used more than once in one object - every one is kept' in out
    assert 'NOTE: the key "x" is used' in out
    assert "REPAIRED" not in out


def test_the_same_key_in_different_objects_is_not_noted():
    assert json_pretty.format_json('[{"id": 1}, {"id": 2}]')[2] == ()


def test_non_ascii_text_is_kept(clipboard):
    clipboard["value"] = '{"city": "Žilina", "emoji": "😀", "escaped": "\\u017e"}'

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"city":"Žilina","emoji":"😀","escaped":"ž"}'


def test_a_lone_surrogate_stays_escaped(clipboard, capsys):
    clipboard["value"] = '{"msg": "cut \\ud83d", "ok": "\\ud83d\\ude00"}'

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"msg":"cut \\ud83d","ok":"😀"}'
    assert "Minified and copied to clipboard:" in capsys.readouterr().out


def test_a_repeated_lone_surrogate_key_can_be_noted(clipboard, capsys):
    clipboard["value"] = '{"\\udc00": 1, "\\udc00": 2}'

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"\\udc00":1,"\\udc00":2}'
    assert 'NOTE: the key "\\udc00" is used' in capsys.readouterr().out
