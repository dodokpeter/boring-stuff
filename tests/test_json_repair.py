# json-pretty: automatic repair of well-known JSON mistakes (issue #95).

import json

import pytest

from cases.devs import json_pretty, json_repair

JIRA = (
    '{{\r\n\r\n{ "lastSeenAt": "2026-12-04T09:41:12Z", "platforms": [ \\{ "platform": "IOS", '
    '"lastSeenAt": "2026-12-04T09:41:12Z" }\r\n\r\n,\r\n{ "platform": "ANDROID", '
    '"lastSeenAt": "2026-11-20T18:05:47Z" }\r\n]\r\n}}}'
)


@pytest.fixture
def clipboard(monkeypatch):
    state = {"value": ""}
    monkeypatch.setattr(json_pretty.pyperclip, "paste", lambda: state["value"])
    monkeypatch.setattr(json_pretty.pyperclip, "copy", lambda text: state.__setitem__("value", text))
    return state


def repaired(text):
    result = json_repair.repair(text)
    assert result is not None, text
    return json.loads(result.text), result.notes


# --- each repair ------------------------------------------------------------------


def test_the_jira_example_from_the_report():
    data, notes = repaired(JIRA)

    assert data == {
        "lastSeenAt": "2026-12-04T09:41:12Z",
        "platforms": [
            {"platform": "IOS", "lastSeenAt": "2026-12-04T09:41:12Z"},
            {"platform": "ANDROID", "lastSeenAt": "2026-11-20T18:05:47Z"},
        ],
    }
    assert "removed the Jira/Confluence {{ ... }} markup" in notes
    assert "removed 1 Jira/Confluence escape (\\{ \\[ ...)" in notes


@pytest.mark.parametrize(
    ("text", "expected", "note"),
    [
        ('{code:json}\n{"a": 1}\n{code}', {"a": 1}, "removed the Jira/Confluence {code} markup"),
        ('{noformat}{"a": 1}{noformat}', {"a": 1}, "removed the Jira/Confluence {noformat} markup"),
        ('```json\n{"a": 1}\n```', {"a": 1}, "removed the Markdown code fence (```)"),
        ('{"a": [1, 2,], "b": 3,}', {"a": [1, 2], "b": 3}, "removed 2 trailing commas"),
        ('{\n  // note\n  "a": 1 /* x */\n}', {"a": 1}, "removed 2 comments"),
        ("{'a': 'b', 'c': [\"d\"]}", {"a": "b", "c": ["d"]}, "changed 3 single-quoted strings to double quotes"),
        ("{“a”: “b”}", {"a": "b"}, "changed 2 smart-quoted strings (“”) to plain quotes"),
        ('{a: 1, b_2: {c: "x"}}', {"a": 1, "b_2": {"c": "x"}}, "put 3 unquoted keys in quotes"),
        (
            '{"a": True, "b": [False, None]}',
            {"a": True, "b": [False, None]},
            "changed 3 Python values (True/False/None) to true/false/null",
        ),
        ('Response 200: {"a": 1}', {"a": 1}, "removed the text before the JSON"),
        ("[INFO] got [1, 2]", [1, 2], "removed the text before the JSON"),
        ("{user} said [x] then {'a': 1,}", {"a": 1}, "removed the text before the JSON"),
        ('see "{" and [1, 2]', [1, 2], "removed the text before the JSON"),
        ('[2026-12-19 12:30:01] INFO {"a": 1}', {"a": 1}, "removed the text before the JSON"),
        ("[docs: see here] got {'a': 1}", {"a": 1}, "removed the text before the JSON"),
        ("[it's done] got [1, 2]", [1, 2], "removed the text before the JSON"),
        ('{"a": 1} -- end of log', {"a": 1}, "removed the text after the JSON"),
    ],
)
def test_each_repair(text, expected, note):
    data, notes = repaired(text)

    assert data == expected
    assert note in notes


def test_a_python_dict_repr_is_repaired():
    data, _notes = repaired("{'name': 'it\\'s', 'ok': True, 'none': None}")

    assert data == {"name": "it's", "ok": True, "none": None}


def test_double_quotes_inside_a_single_quoted_string_are_escaped():
    data, _notes = repaired("{'say': 'he said \"hi\"'}")

    assert data == {"say": 'he said "hi"'}


# --- string values are never changed -------------------------------------------


def test_characters_inside_strings_are_left_alone():
    text = (
        '{"url": "https://x.com//a", "s": "it\'s", "c": "a, ]", "j": "\\\\{", '
        '"p": "True", "k": "key: v", "q": "“q”", "m": "/* no */", }'
    )

    data, notes = repaired(text)

    assert data == {
        "url": "https://x.com//a",
        "s": "it's",
        "c": "a, ]",
        "j": "\\{",
        "p": "True",
        "k": "key: v",
        "q": "“q”",
        "m": "/* no */",
    }
    assert notes == ["removed 1 trailing comma"]


def test_true_false_null_and_numbers_are_kept():
    data, notes = repaired('{"a": true, "b": null, "c": 1e5, "d": -2,}')

    assert data == {"a": True, "b": None, "c": 100000.0, "d": -2}
    assert notes == ["removed 1 trailing comma"]


# --- what is not guessed at ------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1',  # missing bracket
        '{"a": 1 "b": 2}',  # missing comma
        '{"a": 1}\n{"b": 2}',  # several values
        '{"a": 1} see [1]',  # a whole value, then text and another value (issue #149)
        '{"user": "x", "roles": ["a"]} retries: []',
        "{'a': 1} and {'b': 2}",
        '{"items": [1, 2, 3]',  # truncated: the inner value isn't taken for the whole
        '{"user": {"name": "x"}',
        '{"id": 1 "tags": "x"} see [1]',  # broken JSON, then another value
        "{'id': 1 'tags': 'x'} see [1]",
        "{id: 1 tags: 2} see [1]",  # unquoted keys: the colon inside {...} still counts
        "[{'a': 1 'b': 2}] then [1]",
        "this is not json",
        "{'a': 1",
    ],
)
def test_broken_structure_is_not_repaired(text):
    assert json_repair.repair(text) is None


# --- the command ---------------------------------------------------------------------


def test_command_repairs_formats_and_says_so(clipboard, capsys):
    clipboard["value"] = JIRA

    json_pretty.main([])

    assert clipboard["value"].startswith('{\n  "lastSeenAt": "2026-12-04T09:41:12Z",\n  "platforms": [')
    out = capsys.readouterr().out
    assert out.startswith("REPAIRED: the clipboard was not valid JSON - fixed before formatting:\n")
    assert "  - removed the Jira/Confluence {{ ... }} markup" in out
    assert "Pretty-printed and copied to clipboard:" in out


def test_command_minifies_a_repaired_text(clipboard, capsys):
    clipboard["value"] = "{'a': [1, 2,],}"

    json_pretty.main(["--minify"])

    assert clipboard["value"] == '{"a":[1,2]}'
    assert "REPAIRED:" in capsys.readouterr().out


def test_valid_json_is_not_reported_as_repaired(clipboard, capsys):
    clipboard["value"] = '{"a": "it\'s, ]"}'

    json_pretty.main([])

    assert "REPAIRED" not in capsys.readouterr().out


def test_strict_turns_the_repairs_off(clipboard, capsys):
    clipboard["value"] = '{"a": 1,}'

    with pytest.raises(SystemExit) as exc_info:
        json_pretty.main(["--strict", "--minify"])

    assert exc_info.value.code != 0
    assert clipboard["value"] == '{"a": 1,}'
    assert capsys.readouterr().out.startswith("ERROR:")


def test_text_that_cannot_be_repaired_shows_the_error_for_the_original(clipboard, capsys):
    clipboard["value"] = "{{\n{'a': 1\n}}"

    with pytest.raises(SystemExit) as exc_info:
        json_pretty.main([])

    assert exc_info.value.code != 0
    assert clipboard["value"] == "{{\n{'a': 1\n}}"
    out = capsys.readouterr().out
    assert out.startswith("ERROR:")
    assert "Line 1, column 2" in out  # the position in the original text
    assert "Jira/Confluence markup" in out
