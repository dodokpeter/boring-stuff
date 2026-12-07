#! python3
# json-pretty - pretty-print (or minify) the clipboard's JSON text, in
# place - result goes straight back onto the clipboard.
#
# json-pretty            pretty-print (2-space indent)
# json-pretty --minify   minify (no whitespace)
# json-pretty --strict   no automatic repairs (see below)
#
# Text that isn't valid JSON is first repaired where the mistake is a
# well-known one (Jira/Confluence markup, trailing commas, comments, single
# quotes, ... - see cases/devs/json_repair.py, issue #95). A repair is never
# silent: the console says REPAIRED: and lists what was changed.
#
# Text that isn't valid JSON is reported with an upper-case "ERROR:", the
# line and column with a ^ marker, and a plain-language hint for common
# causes (Jira markup, single quotes, trailing commas, ...) - the clipboard
# is left unchanged - also when the repairs didn't help. See issue #93.

import argparse
import json
import re
import sys

import pyperclip

from cases.devs.json_repair import repair
from core.policy import ensure_allowed
from core.stats import record_usage
from core.text_actions import TextActionError

# Characters of the offending line shown on each side of the error position.
CONTEXT_CHARS = 40

# (pattern, hint) - checked against the whole clipboard text; every match
# is listed. The patterns are heuristics: they say what the text looks like,
# not that it's certainly the cause.
HINTS = [
    (
        re.compile(r"^\s*\{\{.*\}\}\s*$|\\[{}\[\]]", re.DOTALL),
        "It looks like Jira/Confluence markup: text wrapped in {{ ... }}, or escaped "
        "brackets like \\{ - copy the JSON without the formatting, or remove the markup.",
    ),
    (
        re.compile(r"'[^'\n]*'\s*:|:\s*'[^'\n]*'"),
        "Single quotes ('...') are used for keys or strings - JSON needs double quotes (\"...\").",
    ),
    (
        re.compile(r",\s*[}\]]"),
        "There is a trailing comma before } or ] - JSON doesn't allow a comma after the last item.",
    ),
    (
        re.compile(r"(^|[\s,{\[])//|/\*"),
        "There are comments (// or /* */) - JSON doesn't allow comments.",
    ),
    (
        re.compile(r"[{,]\s*[A-Za-z_$][\w$]*\s*:"),
        'A key is not in quotes - in JSON every key must be in double quotes ("key": ...).',
    ),
    (
        re.compile(r"[:\[,]\s*(True|False|None)\s*[,}\]]"),
        "True / False / None are Python values - JSON uses true / false / null.",
    ),
]

JSON_START = re.compile(r'\s*[\[{"\-0-9tfn]')


def location(text, error):
    """The error's line, shortened around the position, and a ^ under it."""
    lines = text.splitlines() or [""]
    line = lines[min(error.lineno, len(lines)) - 1]
    column = error.colno - 1
    start = max(0, column - CONTEXT_CHARS)
    end = column + CONTEXT_CHARS
    shown = line[start:end]
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(line) else ""
    return f"  {prefix}{shown}{suffix}\n  {' ' * (len(prefix) + column - start)}^"


def hints(text, error):
    found = [hint for pattern, hint in HINTS if pattern.search(text)]
    if error.msg == "Extra data":
        found.append(
            "There is more text after the first complete JSON value - several JSON values, "
            "or extra text after the JSON."
        )
    if not JSON_START.match(text):
        found.append("The text doesn't start like JSON - is there something before the { or [ ?")
    return found


def explain(text, error):
    """The message for text that json.loads() rejected with `error`."""
    lines = [
        "ERROR: The clipboard does not contain valid JSON - nothing was changed.",
        "",
        f"Line {error.lineno}, column {error.colno}: {error.msg}",
        location(text, error),
    ]
    found = hints(text, error)
    if found:
        lines.append("")
        lines.append("Likely cause:" if len(found) == 1 else "Likely causes:")
        lines.extend(f"  - {hint}" for hint in found)
    return "\n".join(lines)


def format_json(text, minify=False, strict=False):
    """(formatted JSON, repair notes) for `text`: pretty-printed with a
    2-space indent, or minified. Well-known mistakes are repaired first
    unless `strict` - the notes list them. Raises TextActionError with the
    explain() message if the text isn't (repairable) JSON."""
    notes = ()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        repaired = None if strict else repair(text)
        if repaired is None:
            raise TextActionError(explain(text, e)) from e
        data = json.loads(repaired.text)
        notes = tuple(repaired.notes)
    if minify:
        return json.dumps(data, separators=(",", ":")), notes
    return json.dumps(data, indent=2), notes


def main(argv=None):
    ensure_allowed("json-pretty")
    record_usage("json-pretty")
    parser = argparse.ArgumentParser(description="Pretty-print or minify the clipboard's JSON text")
    parser.add_argument("-m", "--minify", action="store_true", help="minify instead of pretty-printing")
    parser.add_argument(
        "--strict", action="store_true", help="don't repair well-known mistakes (Jira markup, trailing commas, ...)"
    )
    args = parser.parse_args(argv)

    text = pyperclip.paste()
    if not text or not text.strip():
        print("ERROR: The clipboard is empty or contains no text - nothing was changed.")
        sys.exit(1)

    try:
        formatted, notes = format_json(text, minify=args.minify, strict=args.strict)
    except TextActionError as e:
        print(e)
        sys.exit(1)
    if notes:
        print("REPAIRED: the clipboard was not valid JSON - fixed before formatting:")
        for note in notes:
            print(f"  - {note}")
        print()

    pyperclip.copy(formatted)
    action = "Minified" if args.minify else "Pretty-printed"
    print(f"{action} and copied to clipboard:")
    print(formatted)


if __name__ == "__main__":
    main()
