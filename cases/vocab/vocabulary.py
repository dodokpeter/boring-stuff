# The day's vocabulary picks (issue #125): words added in translate's popup,
# one JSON line each in ~/.boring-stuff/vocabulary.jsonl, until vocab-digest
# has emailed them - then they're marked sent (kept, never deleted).

import json
import uuid
from datetime import datetime

from core.configuration.settings import (
    CEFR_LEVELS,
    DEFAULT_LANGUAGES,
    DEFAULT_LEVEL,
    check_languages,
    check_levels,
    read,
)
from core.configuration.user_conf import DEFAULT_CONFIG_NAME, config_directory, write_atomically, yaml_handler

FILE_NAME = "vocabulary.jsonl"


def saved_config():
    """BoringStuff.yml as loaded, or {} - read without creating the file."""
    try:
        path = config_directory() / DEFAULT_CONFIG_NAME
        data = yaml_handler().load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except Exception:  # noqa: BLE001 - an unreadable config has the defaults
        data = {}
    return data if isinstance(data, dict) else {}


def saved_value(key):
    """The value of registered setting `key` in BoringStuff.yml, or its
    default - read without creating the file and never prompted for."""
    return read(saved_config(), key)


def languages():
    """The languages worked with (issue #132): code -> Slovak name, in the
    order the emails go. vocab.languages, or en/de/it when it isn't valid."""
    value = saved_value("vocab.languages")
    try:
        check_languages(value)
    except ValueError:
        return dict(DEFAULT_LANGUAGES)
    return {str(code).strip(): str(name).strip() for code, name in value.items()}


def levels():
    """My CEFR level in each language worked with (issue #140): code ->
    level, B1 where vocab.levels gives none or isn't valid."""
    value = saved_value("vocab.levels")
    try:
        check_levels(value)
    except ValueError:
        value = {}
    given = {str(code).strip(): level for code, level in value.items()}
    return {code: given.get(code, DEFAULT_LEVEL) for code in languages()}


def clean_level(value):
    """'B1' for a CEFR level in any case or spacing, else '' (unknown)."""
    level = value.strip().upper() if isinstance(value, str) else ""
    return level if level in CEFR_LEVELS else ""


def vocabulary_path():
    return config_directory() / FILE_NAME


def read_picks():
    """Every pick, oldest first. Lines that aren't a pick are skipped - a
    damaged line must not stop the morning email."""
    path = vocabulary_path()
    if not path.is_file():
        return []
    known = languages()
    picks = []
    for line in file_lines(path):
        try:
            pick = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(pick, dict) and pick.get("id") and pick.get("language") in known:
            picks.append(pick)
    return picks


class RawLine(str):
    """A line of the file that isn't valid JSON: written back as it was."""


def file_lines(path):
    """The file's lines, split on "\n" only: splitlines() would also split a
    pick at a U+2028, U+2029 or U+0085 inside one of its strings (a copied
    sentence), which json.dumps(ensure_ascii=False) leaves as it is."""
    return [line.rstrip("\r") for line in path.read_text(encoding="utf-8").split("\n")]


def write_picks(picks):
    """Write the picks, one JSON line each; a RawLine is written unchanged."""
    path = vocabulary_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = (pick if isinstance(pick, RawLine) else json.dumps(pick, ensure_ascii=False) for pick in picks)
    write_atomically(path, "".join(line + "\n" for line in lines))


def unsent(picks):
    return [pick for pick in picks if not pick.get("sent")]


def same_word(a, b):
    return a["language"] == b["language"] and a["base"].casefold() == b["base"].casefold()


def add_pick(word, now=None):
    """Add `word` (a translator word: language, base, meanings, ...) to the
    picks. Returns False if it's already waiting to be sent."""
    known = languages()
    if word.get("language") not in known:
        raise ValueError(f"Only {', '.join(known.values())} words can be added.")
    picks = read_picks()
    if any(same_word(pick, word) for pick in unsent(picks)):
        return False
    pick = {
        "id": uuid.uuid4().hex,
        "added": (now or datetime.now()).isoformat(timespec="seconds"),
        "sent": None,
        **{key: word.get(key, "") for key in WORD_FIELDS},
    }
    path = vocabulary_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(pick, ensure_ascii=False) + "\n")
    return True


def mark_sent(ids, now=None):
    """Mark the picks with these ids sent."""
    ids = set(ids)
    when = (now or datetime.now()).isoformat(timespec="seconds")
    picks = read_picks_keeping_everything()
    for pick in picks:
        if isinstance(pick, dict) and pick.get("id") in ids:
            pick["sent"] = when
    write_picks(picks)


def set_levels(found):
    """Give the picks in `found` (id -> level) their level, keeping the
    rest of the file as it is."""
    picks = read_picks_keeping_everything()
    for pick in picks:
        if isinstance(pick, dict) and pick.get("id") in found:
            pick["level"] = found[pick["id"]]
    write_picks(picks)


def read_picks_keeping_everything():
    """Like read_picks(), but keeps every line, so rewriting the file loses
    nothing it didn't understand: a line that isn't valid JSON comes back
    as a RawLine (issue #150). Empty lines are dropped."""
    path = vocabulary_path()
    if not path.is_file():
        return []
    kept = []
    for line in file_lines(path):
        if not line.strip():
            continue
        try:
            kept.append(json.loads(line))
        except json.JSONDecodeError:
            kept.append(RawLine(line))
    return kept


def examples(word):
    """The example lines of a word or a pick, as (text, Slovak) pairs: the
    highlighted sentence it came from, then Claude's example (issue #136).
    An empty one is left out."""
    pairs = [
        (word.get("context") or "", word.get("context_sk") or ""),
        (word.get("example") or "", word.get("example_sk") or ""),
    ]
    return [(text.strip(), sk.strip()) for text, sk in pairs if text and text.strip()]


# What a pick keeps of a translated word (see translator.py).
WORD_FIELDS = (
    "language",
    "word",
    "base",
    "article",
    "plural",
    "part_of_speech",
    "level",
    "meanings",
    "example",
    "example_sk",
    "context",
    "context_sk",
)
