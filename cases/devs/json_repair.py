# Repairs for well-known JSON mistakes, used by json-pretty (issue #95):
# Jira/Confluence markup, Markdown code fences, trailing commas, comments,
# single and smart quotes, unquoted keys, Python literals and extra text
# before/after the JSON.
#
# Everything except the outer wrappers is done by one pass over the text
# that knows whether it is inside a string value, so e.g. "https://x",
# "it's" or "a, ]" inside a string are never changed. Structurally broken
# JSON (missing brackets or commas, truncated text) is not guessed at.

import json
import re
from collections import Counter
from dataclasses import dataclass, field

MARKDOWN_FENCE = re.compile(r"^\s*```[\w+-]*[ \t]*\r?\n(.*?)\r?\n[ \t]*```\s*$", re.DOTALL)
CONFLUENCE_BLOCK = re.compile(r"^\s*\{(code|noformat)(?::[^}]*)?\}(.*?)\{\1\}\s*$", re.DOTALL)

# Most "{" / "[" positions tried as the start of the JSON when there is text
# before it.
MAX_START_CANDIDATES = 20

SMART_OPEN = {"“": "”", "‘": "’"}  # “ ” and ‘ ’
PYTHON_LITERALS = {"True": "true", "False": "false", "None": "null"}
WORD_START = re.compile(r"[A-Za-z_$]")
WORD = re.compile(r"[A-Za-z_$][\w$]*")


@dataclass
class Repaired:
    text: str
    notes: list = field(default_factory=list)


def plural(count, word, words=None):
    return f"{count} {word if count == 1 else (words or word + 's')}"


def strip_wrappers(text):
    """Remove markup around the whole JSON: a ``` code fence, a Confluence
    {code}/{noformat} block, a Jira/Confluence {{ ... }} monospace wrapper.
    Returns (text, notes)."""
    notes = []
    match = MARKDOWN_FENCE.match(text)
    if match:
        text = match.group(1)
        notes.append("removed the Markdown code fence (```)")
    match = CONFLUENCE_BLOCK.match(text)
    if match:
        text = match.group(2)
        notes.append(f"removed the Jira/Confluence {{{match.group(1)}}} markup")
    stripped = text.strip()
    if stripped.startswith("{{") and stripped.endswith("}}"):
        text = stripped[2:-2]
        notes.append("removed the Jira/Confluence {{ ... }} markup")
    return text, notes


def fix_tokens(text):
    """One pass over `text` outside string values: drop \\{ \\} \\[ \\]
    escapes, comments and trailing commas; turn single/smart-quoted strings
    into double-quoted ones; quote unquoted keys; turn True/False/None into
    true/false/null. Returns (text, Counter of what was changed)."""
    out, counts, i, n = [], Counter(), 0, len(text)

    def next_significant(j):
        while j < n and text[j].isspace():
            j += 1
        return text[j] if j < n else ""

    while i < n:
        c = text[i]
        if c == '"':  # a proper string: copy it as it is
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif c in ("'", *SMART_OPEN, "”"):
            close = SMART_OPEN.get(c, c)
            j, chars = i + 1, []
            while j < n and text[j] != close and text[j] != "\n":
                if text[j] == "\\" and j + 1 < n:
                    chars.append(text[j + 1] if text[j + 1] in "'’" else text[j : j + 2])
                    j += 2
                    continue
                chars.append('\\"' if text[j] == '"' else text[j])
                j += 1
            if j >= n or text[j] != close:  # not a string after all - leave it
                out.append(c)
                i += 1
                continue
            out.append('"' + "".join(chars) + '"')
            counts["smart quotes" if c != "'" else "single quotes"] += 1
            i = j + 1
        elif c == "\\" and i + 1 < n and text[i + 1] in "{}[]":
            counts["jira escapes"] += 1
            i += 1  # drop the backslash, keep the bracket
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
            counts["comments"] += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                out.append(c)
                i += 1
                continue
            i = end + 2
            counts["comments"] += 1
        elif c in "}]":
            k = len(out) - 1
            while k >= 0 and out[k].isspace():
                k -= 1
            if k >= 0 and out[k] == ",":
                del out[k]
                counts["trailing commas"] += 1
            out.append(c)
            i += 1
        elif WORD_START.match(c) and not (out and (out[-1][-1:].isalnum() or out[-1][-1:] in "_$.")):
            word = WORD.match(text, i).group(0)
            end = i + len(word)
            if next_significant(end) == ":" and word not in ("true", "false", "null"):
                out.append(f'"{word}"')
                counts["keys"] += 1
            elif word in PYTHON_LITERALS:
                out.append(PYTHON_LITERALS[word])
                counts["python"] += 1
            else:
                out.append(word)
            i = end
        else:
            out.append(c)
            i += 1
    return "".join(out), counts


def token_notes(counts):
    notes = []
    if counts["jira escapes"]:
        notes.append(f"removed {plural(counts['jira escapes'], 'Jira/Confluence escape')} (\\{{ \\[ ...)")
    if counts["comments"]:
        notes.append(f"removed {plural(counts['comments'], 'comment')}")
    if counts["trailing commas"]:
        notes.append(f"removed {plural(counts['trailing commas'], 'trailing comma')}")
    if counts["single quotes"]:
        notes.append(f"changed {plural(counts['single quotes'], 'single-quoted string')} to double quotes")
    if counts["smart quotes"]:
        notes.append(f"changed {plural(counts['smart quotes'], 'smart-quoted string')} (“”) to plain quotes")
    if counts["keys"]:
        notes.append(f"put {plural(counts['keys'], 'unquoted key')} in quotes")
    if counts["python"]:
        notes.append(f"changed {plural(counts['python'], 'Python value')} (True/False/None) to true/false/null")
    return notes


def parses(text):
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return False
    return True


def starts_a_value(text):
    """True if `text` begins with a complete JSON value (text after it
    allowed)."""
    try:
        json.JSONDecoder().raw_decode(text)
    except json.JSONDecodeError:
        return False
    return True


def blocks_a_later_start(prefix):
    """True if the JSON can't start after `prefix`: the start would be
    inside a bracket opened in the prefix (truncated JSON: '{"items": [1, 2]'
    must not become [1, 2]), or the prefix holds a closed {...} / [...] that
    looks like JSON but didn't parse (broken JSON followed by another
    value). Looks like JSON: a double-quoted string in it, a single-quoted
    one opened right after a bracket or a comma, or a colon directly inside
    {...}. A bracket of plain text, such as "[INFO]" or a log time
    "[2026-12-19 12:30:01]", doesn't count (issue #149)."""
    stack, looks_like_json, in_string, last, i = [], False, False, "", 0
    while i < len(prefix):
        c = prefix[i]
        if in_string:
            if c == "\\":
                i += 1
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
            looks_like_json = looks_like_json or bool(stack)
        elif c in "{[":
            stack.append(c)
        elif c in "}]" and stack:
            stack.pop()
            if not stack and looks_like_json:
                return True
        elif c == "'" and stack and last in "{[,":
            looks_like_json = True
        elif c == ":" and stack and stack[-1] == "{":
            looks_like_json = True
        if not stack and c in "}]":
            looks_like_json = False
        if not c.isspace():
            last = c
        i += 1
    return bool(stack)


def repair(text):
    """A Repaired(text, notes) whose text is valid JSON, or None if the known
    repairs don't make it valid. Meant for text that already failed strict
    parsing."""
    core, notes = strip_wrappers(text)
    end = max(core.rfind("}"), core.rfind("]"))
    starts = [i for i, c in enumerate(core) if c in "{["][:MAX_START_CANDIDATES]
    for start in starts:
        if start > end:
            break
        if core[:start].rstrip().endswith(("}", "]")):
            break  # another JSON value before it - several values aren't guessed at
        if blocks_a_later_start(core[:start]):
            break  # inside, or after, broken JSON - a part of it isn't guessed at
        fixed, counts = fix_tokens(core[start : end + 1])
        if not parses(fixed):
            if starts_a_value(fixed):
                return None  # a whole value here and more after it: which one is meant isn't guessed (issue #149)
            continue
        result = notes + token_notes(counts)
        if core[:start].strip():
            result.append("removed the text before the JSON")
        if core[end + 1 :].strip():
            result.append("removed the text after the JSON")
        return Repaired(fixed, result)
    return None
