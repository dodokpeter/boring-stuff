# The settings registry (issue #97): every key, its default and its check -
# and a guard that no command reads a config key the registry doesn't know.

import ast
from pathlib import Path

import pytest

from core.configuration import settings
from core.configuration.settings import read, setting

REPO = Path(__file__).resolve().parent.parent

EXPECTED_KEYS = {
    "cloud.folder",
    "cloud.share",
    "cloud.output",
    "summarizator.language",
    "summarizator.maxParts",
    "wallpaper.directory",
    "splitfiles.minutes",
    "splitfiles.pdf_pages_per_part",
    "daterename.format",
    "shrink.max_side",
    "shrink.jpeg_quality",
    "outlook.dropFolderName",
    "outlook.pdfLinks",
    "batch.scheduleTime",
    "policy.disabled",
    "hotkeys",
    "me.vocab-summary-email",
    "vocab.digestTime",
    "vocab.en.folder",
    "vocab.de.folder",
    "vocab.it.folder",
    "vocab.languages",
    "vocab.levels",
    "vocab.model",
    "vocab.dictionaries.en",
    "vocab.dictionaries.de",
    "vocab.dictionaries.it",
    "leadsAT.query",
    "leadsAT.cpv",
    "leadsAT.keywords",
    "leadsAT.recipients",
    "leadsAT.lookbackDays",
    "leadsAT.emptyDraft",
    "leadsAT.time",
    "leadsAT.model",
    "leadsAT.sources",
    "leadsAT.goNoGoScore",
    "leadsAT.skillsFile",
    "leadsAT.aiMonthlyCapUsd",
    "leadsAT.awardsDay",
    "leadsSK.query",
    "leadsSK.cpv",
    "leadsSK.keywords",
    "leadsSK.recipients",
    "leadsSK.lookbackDays",
    "leadsSK.emptyDraft",
    "leadsSK.sources",
    "leadsSK.awardsDay",
    "leadsSK.time",
    "leadsESA.keywords",
    "leadsESA.countries",
    "leadsESA.minScore",
    "leadsESA.recipients",
    "leadsESA.emptyDraft",
    "leadsESA.time",
}


def test_the_registry_lists_every_known_key_once():
    keys = [s.key for s in settings.SETTINGS]

    assert len(keys) == len(set(keys))
    assert set(keys) == EXPECTED_KEYS


@pytest.mark.parametrize("entry", settings.SETTINGS, ids=lambda s: s.key)
def test_every_setting_is_complete_and_its_default_passes_its_check(entry):
    assert entry.type in {
        settings.TEXT,
        settings.NUMBER,
        settings.CHOICE_OR_TEXT,
        settings.FOLDER,
        settings.URL,
        settings.TIME,
        settings.DATE_FORMAT,
        settings.COMMANDS,
        settings.HOTKEYS,
        settings.LANGUAGES,
        settings.LEVELS,
    }
    assert entry.label and entry.description and entry.commands
    assert entry.check is not None
    if entry.default is not None:
        entry.validate(entry.default)


def test_required_settings():
    assert {s.key for s in settings.SETTINGS if s.required} == {
        "cloud.folder",
        "wallpaper.directory",
    }


def test_language_offers_the_agreed_choices():
    assert setting("summarizator.language").choices == ("document", "slovak", "english", "czech", "german")


def test_an_unknown_key_is_an_error():
    with pytest.raises(KeyError, match="not in the settings registry"):
        setting("summarizator.maxparts")


# --- read() ------------------------------------------------------------------------


def test_read_returns_the_value_or_the_default():
    config = {"summarizator": {"maxParts": 80}}

    assert read(config, "summarizator.maxParts") == 80
    assert read(config, "summarizator.language") == "document"
    assert read({}, "daterename.format") == "%Y-%m-%d_%H-%M-%S"


def test_read_falls_back_when_a_section_is_not_a_mapping_or_the_value_is_empty():
    assert read({"summarizator": "oops"}, "summarizator.maxParts") == 50
    assert read({"summarizator": {"maxParts": None}}, "summarizator.maxParts") == 50


# --- checks ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "good", "bad"),
    [
        ("summarizator.maxParts", [1, 80], [0, -3, "5", True, 2.5]),
        ("summarizator.language", ["slovak", "Klingon"], ["", "  ", 5]),
        ("batch.scheduleTime", ["03:00:00", "23:59:00"], ["3:00:00", "03:00:30", "24:00:00", 300]),
        ("daterename.format", ["%Y-%m-%d", "%Y%m%d_%H%M"], ["", "date", "%Y/%m/%d", "%H:%M"]),
        ("outlook.dropFolderName", ["emails-to-process"], ["", "a/b", "a\\b"]),
        ("outlook.pdfLinks", ["ask", "on", "off"], ["", "yes", True, None]),
        ("policy.disabled", [[], ["yt", "summarizator"], ()], ["yt", [""], [3], ["boring-admin"]]),
        (
            "vocab.levels",
            [{}, {"de": "B1", "it": "A2"}, {"fr": "C2"}],
            [[], "B1", {"de": "b1"}, {"de": "D1"}, {"German": "B1"}],
        ),
    ],
)
def test_checks(key, good, bad):
    for value in good:
        setting(key).validate(value)
    for value in bad:
        with pytest.raises(ValueError):
            setting(key).validate(value)


def test_folder_checks(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    full = tmp_path / "full"
    full.mkdir()
    (full / "a.jpg").write_bytes(b"x")

    setting("cloud.folder").validate(str(empty))
    with pytest.raises(ValueError, match="not an accessible directory"):
        setting("cloud.folder").validate(str(tmp_path / "missing"))
    setting("wallpaper.directory").validate(str(full))
    with pytest.raises(ValueError, match="is empty"):
        setting("wallpaper.directory").validate(str(empty))


# --- guard: no command reads a key outside the registry ------------------------------

CONFIG_READERS = {"load_config", "load_config_value"}

# Modules that load the whole config and pick keys with settings.read() - read()
# itself refuses unknown keys.
REVIEWED_LOAD_CONFIG = {
    "cases/devs/hotkeys/setup_hotkeys.py",
    "cases/devs/summarizator.py",
    "cases/pictures/shrink.py",
    "cases/webs/splitfiles.py",
    "cases/wins/daterename.py",
    "cases/wins/email_extract.py",
}


def python_files():
    for folder in ("cases", "core"):
        for path in (REPO / folder).rglob("*.py"):
            if "core/configuration" not in path.as_posix():
                yield path


def called_name(node):
    function = node.func
    return function.id if isinstance(function, ast.Name) else getattr(function, "attr", None)


def test_no_command_reads_a_config_key_outside_the_registry():
    problems = []
    for path in python_files():
        relative = path.relative_to(REPO).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = called_name(node)
            if name == "load_config_value":
                literal_keys = [a for a in node.args[3:] if isinstance(a, ast.Constant)]
                if literal_keys:
                    problems.append(f"{relative}:{node.lineno} load_config_value with literal keys")
            elif name == "load_config" and relative not in REVIEWED_LOAD_CONFIG:
                problems.append(f"{relative}:{node.lineno} load_config outside the reviewed modules")
            elif isinstance(node.func, ast.Name) and name in ("setting", "read"):
                keys = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                problems.extend(f"{relative}:{node.lineno} unknown key {k}" for k in keys if k not in EXPECTED_KEYS)
    assert problems == []


# --- hotkeys (issue #109) ---


@pytest.mark.parametrize(
    ("text", "parsed", "described"),
    [
        ("^!s", ("^!", "s"), "Ctrl+Alt+S"),
        ("!^S", ("^!", "s"), "Ctrl+Alt+S"),
        ("#+F5", ("+#", "f5"), "Shift+Win+F5"),
        ("^!Esc", ("^!", "escape"), "Ctrl+Alt+Escape"),
        ("^Numpad1", ("^", "numpad1"), "Ctrl+Numpad1"),
        ("^!0", ("^!", "0"), "Ctrl+Alt+0"),
    ],
)
def test_a_hotkey_is_parsed_and_described(text, parsed, described):
    assert settings.parse_hotkey(text) == parsed
    assert settings.describe_hotkey(text) == described


@pytest.mark.parametrize("text", ["s", "^", "^!", "Ctrl+Alt+S", "^^s", "^!Banana", "^! s", "", None, 5])
def test_an_invalid_hotkey_is_refused(text):
    with pytest.raises(ValueError):
        settings.parse_hotkey(text)


def test_hotkeys_check_accepts_installed_commands():
    setting("hotkeys").validate({"clipsave": "^!s", "b64d": "^!d"})


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (["clipsave"], "command: hotkey"),
        ({"no-such-command": "^!s"}, "not a Boring Stuff command"),
        ({"clipsave": "Ctrl+S"}, "not a hotkey"),
        ({"clipsave": "^!s", "b64d": "!^S"}, r"Ctrl\+Alt\+S is used twice: for clipsave and b64d"),
        ({"": "^!s"}, "has no command"),
    ],
)
def test_hotkeys_check_refuses(value, message):
    with pytest.raises(ValueError, match=message):
        setting("hotkeys").validate(value)


def test_no_hotkeys_by_default():
    assert read({}, "hotkeys") == {}
