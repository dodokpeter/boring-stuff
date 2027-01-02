# The registry of every key in ~/.boring-stuff/BoringStuff.yml that the
# code reads: its type, code default, label, description, the commands that
# use it and the check for a value. Commands take their defaults and checks
# from here, so each exists in one place only, and Boring admin (issue #98)
# builds its window from this list. See issue #97.
#
# A setting with default=None is required: the command asks for it on first
# use (load_config_value) and saves the answer.
#
# An addon (core/addons.py) brings its own settings: all_settings() has them
# too, and setting() and read() find them.

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core.addons import load_addons

TEXT = "text"
NUMBER = "number"
CHOICE_OR_TEXT = "choice_or_text"
FOLDER = "folder"
URL = "url"
TIME = "time"
DATE_FORMAT = "date_format"
COMMANDS = "commands"
HOTKEYS = "hotkeys"
LANGUAGES = "languages"
LEVELS = "levels"


# --- checks: each raises ValueError with a message for the user ----------------


def check_existing_folder(value):
    if not Path(str(value)).is_dir():
        raise ValueError(f"'{value}' is not an accessible directory.")


def check_folder_with_files(value):
    directory = Path(str(value))
    if not directory.is_dir():
        raise ValueError(f"'{value}' is not a directory.")
    if not any(directory.iterdir()):
        raise ValueError(f"'{value}' is empty - add some pictures to it first.")


def check_not_empty(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("The value must not be empty.")


def check_folder_name(value):
    if not value or not isinstance(value, str) or "/" in value or "\\" in value:
        raise ValueError(f"'{value}' must be a plain folder name, not a path.")


def check_positive_whole_number(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"'{value}' is not a positive whole number.")


TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d):00$")


def check_schedule_time(value):
    """24-hour HH:MM:SS with seconds "00" - Windows Task Scheduler has no
    finer precision (see batch_schedule.py)."""
    if not isinstance(value, str) or not TIME_PATTERN.match(value):
        raise ValueError(
            f"'{value}' must be 24-hour HH:MM:SS with seconds \"00\" "
            "(e.g. 03:00:00 or 21:00:00) - Windows Task Scheduler has no finer precision."
        )


INVALID_NAME_CHARS = re.compile(r'[\\/:*?"<>|]')


def check_date_format(value):
    """A strftime format that produces a usable piece of a file name."""
    check_not_empty(value)
    try:
        sample = datetime(2026, 12, 5, 14, 3, 27).strftime(value)
    except ValueError as error:
        raise ValueError(f"'{value}' is not a valid date format ({error}).") from error
    if sample == value or "%" not in value:
        raise ValueError(f"'{value}' contains no date codes such as %Y or %d.")
    if INVALID_NAME_CHARS.search(sample):
        raise ValueError(f"'{value}' produces '{sample}', which can't be part of a file name.")


def check_jpeg_quality(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 95:
        raise ValueError(f"'{value}' is not a JPEG quality from 1 to 95.")


def check_url(value):
    if not isinstance(value, str) or not re.match(r"^https?://\S+$", value.strip()):
        raise ValueError(f"'{value}' is not an http(s) URL.")


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def check_optional_email(value):
    """Empty (no email) or one email address."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return
    if not isinstance(value, str) or not EMAIL_PATTERN.match(value.strip()):
        raise ValueError(f"'{value}' is not an email address.")


def check_optional_emails(value):
    """Empty (none) or email addresses separated by ; or ,."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return
    if not isinstance(value, str):
        raise ValueError(f"'{value}' is not a list of email addresses.")
    for part in re.split(r"[;,]", value):
        if part.strip() and not EMAIL_PATTERN.match(part.strip()):
            raise ValueError(f"'{part.strip()}' is not an email address - separate addresses with ;")


CPV_CODE = re.compile(r"^\d{8}$")


def check_cpv_codes(value):
    """One or more 8-digit CPV codes, separated by spaces or commas."""
    codes = re.split(r"[\s,;]+", str(value or "").strip())
    if not value or not str(value).strip() or not all(CPV_CODE.match(code) for code in codes):
        raise ValueError(f"'{value}' must be 8-digit CPV codes separated by spaces, e.g. 72000000 48000000.")


def check_optional_text(value):
    if value is not None and not isinstance(value, str):
        raise ValueError(f"'{value}' must be text.")


def check_on_off(value):
    if str(value).strip().lower() not in ("on", "off"):
        raise ValueError(f"'{value}' must be on or off.")


PDF_LINKS = ("ask", "on", "off")


def check_pdf_links(value):
    if str(value).strip().lower() not in PDF_LINKS:
        raise ValueError(f"'{value}' must be ask, on or off.")


LEADS_SOURCES = ("ted", "national")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def check_lead_sources(value):
    """One or more of ted, national, separated by spaces or commas."""
    words = [word for word in re.split(r"[\s,;]+", str(value or "").strip().lower()) if word]
    if not words:
        raise ValueError("Name at least one source: ted, national.")
    unknown = [word for word in words if word not in LEADS_SOURCES]
    if unknown:
        raise ValueError(f"Unknown source {', '.join(unknown)} - use ted, national.")


COUNTRY_CODE = re.compile(r"^[A-Za-z]{2}$")


def check_country_codes(value):
    """One or more two-letter country codes, separated by spaces or commas."""
    codes = [code for code in re.split(r"[\s,;]+", str(value or "").strip()) if code]
    if not codes or not all(COUNTRY_CODE.match(code) for code in codes):
        raise ValueError(f"'{value}' must be two-letter country codes separated by commas, e.g. AT, SK.")


def check_weekday_or_off(value):
    if str(value).strip().lower() not in (*WEEKDAYS, "off"):
        raise ValueError(f"'{value}' must be a weekday (monday ... sunday) or off.")


def check_whole_number(value):
    """0 or more."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"'{value}' must be a whole number, 0 or more.")


def check_optional_folder(value):
    """Empty (off) or an accessible directory."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return
    check_existing_folder(value)


def check_word_url(value):
    """An http(s) URL with {word} where the looked-up word goes."""
    check_url(value)
    if "{word}" not in value:
        raise ValueError(f"'{value}' has no {{word}} - put it where the word goes in the URL.")


DEFAULT_LANGUAGES = {"en": "angličtina", "de": "nemčina", "it": "taliančina"}
LANGUAGE_CODE = re.compile(r"^[a-z]{2,3}$")


def check_languages(value):
    """Language code -> its Slovak name, at least one (issue #132)."""
    if not isinstance(value, dict) or not value:
        raise ValueError("Expected at least one language.")
    for code, name in value.items():
        if not isinstance(code, str) or not LANGUAGE_CODE.match(code.strip()) or code.strip() == "sk":
            raise ValueError(f"'{code}' is not a language code such as en, de or it (two or three small letters).")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Language '{code}' has no name.")


CEFR_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
DEFAULT_LEVEL = "B1"  # a language with no level in vocab.levels


def check_levels(value):
    """Language code -> CEFR level (issue #140). Empty: every language is
    B1. A code that isn't in vocab.languages is ignored where it's read."""
    if not isinstance(value, dict):
        raise ValueError("Expected language codes, each with a level such as de: B1.")
    for code, level in value.items():
        if not isinstance(code, str) or not LANGUAGE_CODE.match(code.strip()):
            raise ValueError(f"'{code}' is not a language code such as en, de or it (two or three small letters).")
        if level not in CEFR_LEVELS:
            raise ValueError(f"Language '{code}': '{level}' is not a level - use one of {', '.join(CEFR_LEVELS)}.")


ALWAYS_ALLOWED_COMMAND = "boring-admin"  # the way back - see core/policy.py


def check_command_list(value):
    if not isinstance(value, (list, tuple)):
        raise ValueError("Expected a list of command names.")
    for name in value:
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"'{name}' is not a command name.")
    if ALWAYS_ALLOWED_COMMAND in value:
        raise ValueError(f"{ALWAYS_ALLOWED_COMMAND} can't be switched off - it's how commands are switched back on.")


# Global hotkeys (issue #109), written in AutoHotkey v2 notation: modifiers
# ^ Ctrl, ! Alt, + Shift, # Win, then one key - "^!s" is Ctrl+Alt+S.
HOTKEY_MODIFIERS = {"^": "Ctrl", "!": "Alt", "+": "Shift", "#": "Win"}
HOTKEY_MODIFIER_ORDER = "^!+#"
HOTKEY_KEY_ALIASES = {"esc": "escape", "del": "delete", "ins": "insert", "return": "enter"}
HOTKEY_NAMED_KEYS = {
    *(f"f{number}" for number in range(1, 25)),
    *(f"numpad{number}" for number in range(10)),
    "numpadadd", "numpadsub", "numpadmult", "numpaddiv", "numpaddot", "numpadenter",
    "space", "tab", "enter", "escape", "backspace", "delete", "insert",
    "home", "end", "pgup", "pgdn", "up", "down", "left", "right",
    "printscreen", "pause", "appskey",
}  # fmt: skip
HOTKEY_PATTERN = re.compile(r"^([\^!+#]+)([A-Za-z0-9]+)$")


def parse_hotkey(text):
    """(modifiers in a fixed order, key in lower case) of an AutoHotkey
    hotkey such as "^!s" - the form two hotkeys are compared in. Raises
    ValueError for anything else."""
    match = HOTKEY_PATTERN.match(text.strip()) if isinstance(text, str) else None
    if not match:
        raise ValueError(
            f"'{text}' is not a hotkey - use modifiers ^ Ctrl, ! Alt, + Shift, # Win and one key, "
            "e.g. ^!s for Ctrl+Alt+S."
        )
    modifiers, key = match.groups()
    if len(set(modifiers)) != len(modifiers):
        raise ValueError(f"'{text}' repeats a modifier.")
    key = HOTKEY_KEY_ALIASES.get(key.lower(), key.lower())
    if len(key) > 1 and key not in HOTKEY_NAMED_KEYS:
        raise ValueError(f"'{text}': '{match.group(2)}' is not a key name (e.g. a letter, a digit, F5, Space, Home).")
    return "".join(m for m in HOTKEY_MODIFIER_ORDER if m in modifiers), key


def describe_hotkey(text):
    """ "^!s" -> "Ctrl+Alt+S"."""
    modifiers, key = parse_hotkey(text)
    return "+".join([*(HOTKEY_MODIFIERS[m] for m in modifiers), key.upper() if len(key) == 1 else key.title()])


def check_hotkeys(value):
    """{command: hotkey} - every hotkey valid, none used twice, and every
    command installed."""
    if not isinstance(value, dict):
        raise ValueError("Expected command: hotkey pairs, e.g. clipsave: ^!s")
    from core.policy import installed_commands  # policy imports this module

    known = installed_commands()
    seen = {}
    for command, hotkey in value.items():
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f"Hotkey '{hotkey}' has no command.")
        if command not in known:
            raise ValueError(f"'{command}' is not a Boring Stuff command.")
        parsed = parse_hotkey(hotkey)
        if parsed in seen:
            raise ValueError(f"{describe_hotkey(hotkey)} is used twice: for {seen[parsed]} and {command}.")
        seen[parsed] = command


# --- the registry --------------------------------------------------------------


@dataclass(frozen=True)
class Setting:
    key: str  # dotted path, e.g. "summarizator.maxParts"
    type: str
    default: object
    label: str
    description: str
    commands: tuple
    check: object = None
    choices: tuple = ()
    minimum: int = None
    path: tuple = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "path", tuple(self.key.split(".")))

    @property
    def required(self):
        return self.default is None

    def validate(self, value):
        """Raise ValueError if `value` isn't valid for this setting."""
        if self.check is not None:
            self.check(value)


SETTINGS = (
    Setting(
        "cloud.folder",
        FOLDER,
        None,
        "Cloud folder root",
        "Your Google Drive / OneDrive folder (e.g. the Google Drive for Desktop mount).",
        ("move-to", "yt", "batch", "config-backup"),
        check_existing_folder,
    ),
    Setting(
        "cloud.share",
        TEXT,
        "share",
        "Share subfolder",
        "Subfolder of the cloud folder for 'Move to share'.",
        ("move-to",),
        check_not_empty,
    ),
    Setting(
        "cloud.output",
        TEXT,
        "output",
        "Output subfolder",
        "Subfolder of the cloud folder for 'Move to output' and yt -c.",
        ("move-to", "yt"),
        check_not_empty,
    ),
    Setting(
        "summarizator.language",
        CHOICE_OR_TEXT,
        "document",
        "Summary language",
        "'document' = the document's own language; otherwise a language name.",
        ("summarizator",),
        check_not_empty,
        choices=("document", "slovak", "english", "czech", "german"),
    ),
    Setting(
        "summarizator.maxParts",
        NUMBER,
        50,
        "Maximum parts",
        "A document that needs more parts is refused before anything is sent to Claude.",
        ("summarizator",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "wallpaper.directory",
        FOLDER,
        None,
        "Wallpaper folder",
        "The folder background picks a random picture from.",
        ("background",),
        check_folder_with_files,
    ),
    Setting(
        "splitfiles.minutes",
        NUMBER,
        30,
        "Video part length (minutes)",
        "Default part length when splitting an .mp4.",
        ("splitfiles",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "splitfiles.pdf_pages_per_part",
        NUMBER,
        10,
        "PDF pages per part",
        "Default number of pages per part when splitting a .pdf.",
        ("splitfiles",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "shrink.max_side",
        NUMBER,
        1920,
        "Picture size (pixels)",
        "shrink scales a picture's longest side down to this (never up).",
        ("shrink",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "shrink.jpeg_quality",
        NUMBER,
        85,
        "JPEG quality",
        "The quality shrink saves a picture at: 1-95, higher is better and bigger.",
        ("shrink",),
        check_jpeg_quality,
        minimum=1,
    ),
    Setting(
        "daterename.format",
        DATE_FORMAT,
        "%Y-%m-%d_%H-%M-%S",
        "Date format in file names",
        "The date put in front of a renamed file's name (Python strftime codes).",
        ("daterename",),
        check_date_format,
    ),
    Setting(
        "outlook.dropFolderName",
        TEXT,
        "emails-to-process",
        "E-mail drop folder",
        "Folder inside ~/.boring-stuff where .msg files wait to be processed.",
        ("email-extract",),
        check_folder_name,
    ),
    Setting(
        "outlook.pdfLinks",
        CHOICE_OR_TEXT,
        "ask",
        "PDF links in e-mails",
        "ask: email-extract shows the links to PDFs in an e-mail and asks before downloading them; on: it "
        "downloads them without asking; off: never. Opening a link can tell the sender when you did.",
        ("email-extract",),
        check_pdf_links,
        choices=PDF_LINKS,
    ),
    Setting(
        "batch.scheduleTime",
        TIME,
        "03:00:00",
        "Daily batch time",
        "When Windows Task Scheduler runs the daily batch (HH:MM:00).",
        ("batch-schedule",),
        check_schedule_time,
    ),
    Setting(
        "policy.disabled",
        COMMANDS,
        (),
        "Switched-off commands",
        "Commands not allowed to run on this device (e.g. because of a company policy). "
        "All commands are allowed by default.",
        ("every command",),
        check_command_list,
    ),
    Setting(
        "hotkeys",
        HOTKEYS,
        {},
        "Global hotkeys",
        "Keyboard shortcuts that start a command from anywhere, e.g. clipsave: ^!s for Ctrl+Alt+S "
        "(^ Ctrl, ! Alt, + Shift, # Win). Needs AutoHotkey v2; apply with boring-setup hotkeys.",
        ("boring-setup",),
        check_hotkeys,
    ),
)

VOCAB_SETTINGS = (
    Setting(
        "me.vocab-summary-email",
        TEXT,
        "",
        "Vocabulary email",
        "Where vocab-digest sends the morning vocabulary emails (through Outlook). Empty: no email.",
        ("vocab-digest",),
        check_optional_email,
    ),
    Setting(
        "vocab.digestTime",
        TIME,
        "07:00:00",
        "Vocabulary email time",
        "When Windows Task Scheduler runs vocab-digest each morning (HH:MM:00); "
        "a run missed while the PC was off happens after it starts. Apply with boring-setup vocab.",
        ("vocab-digest",),
        check_schedule_time,
    ),
    Setting(
        "vocab.en.folder",
        FOLDER,
        "",
        "English vocabulary folder",
        "vocab-digest also saves the English words here as YYYY-MM-DD_words_from_pc.md "
        "(a second run that day adds to it). Empty: no file. "
        "me.vocab-summary-email.en: off in the YAML file sends no English email.",
        ("vocab-digest",),
        check_optional_folder,
    ),
    Setting(
        "vocab.de.folder",
        FOLDER,
        "",
        "German vocabulary folder",
        "vocab-digest also saves the German words here as YYYY-MM-DD_words_from_pc.md "
        "(a second run that day adds to it). Empty: no file. "
        "me.vocab-summary-email.de: off in the YAML file sends no German email.",
        ("vocab-digest",),
        check_optional_folder,
    ),
    Setting(
        "vocab.it.folder",
        FOLDER,
        "",
        "Italian vocabulary folder",
        "vocab-digest also saves the Italian words here as YYYY-MM-DD_words_from_pc.md "
        "(a second run that day adds to it). Empty: no file. "
        "me.vocab-summary-email.it: off in the YAML file sends no Italian email.",
        ("vocab-digest",),
        check_optional_folder,
    ),
    Setting(
        "vocab.languages",
        LANGUAGES,
        DEFAULT_LANGUAGES,
        "Vocabulary languages",
        "The languages translate detects and offers, as code: Slovak name (en: angličtina). "
        "vocab-digest sends one email per language, in this order. "
        "Add vocab.dictionaries.<code> in the YAML file for a new language's Dictionary button.",
        ("translate", "vocab-digest"),
        check_languages,
    ),
    Setting(
        "vocab.levels",
        LEVELS,
        {},
        "Vocabulary levels",
        "Your CEFR level (A1-C2) in each language, as code: level (de: B1). vocab-digest puts the words "
        "at your level and one above first; translate picks a sentence's unknown words for it. "
        "A language with no level is B1.",
        ("translate", "vocab-digest"),
        check_levels,
    ),
    Setting(
        "vocab.model",
        TEXT,
        "sonnet",
        "Translation model",
        "The Claude model translate asks: sonnet (default), haiku or opus. Each answer takes about "
        "5 seconds, mostly starting Claude Code; haiku is no faster and now and then mixes in another language.",
        ("translate",),
        check_not_empty,
    ),
    Setting(
        "vocab.dictionaries.en",
        URL,
        "https://dictionary.cambridge.org/dictionary/english/{word}",
        "English dictionary",
        "Opened by translate's Dictionary button; {word} is the word's base form.",
        ("translate",),
        check_word_url,
    ),
    Setting(
        "vocab.dictionaries.de",
        URL,
        "https://www.dict.cc/?s={word}",
        "German dictionary",
        "Opened by translate's Dictionary button; {word} is the word's base form.",
        ("translate",),
        check_word_url,
    ),
    Setting(
        "vocab.dictionaries.it",
        URL,
        "https://www.wordreference.com/itit/{word}",
        "Italian dictionary",
        "Opened by translate's Dictionary button; {word} is the word's base form.",
        ("translate",),
        check_word_url,
    ),
)

LEADS_SETTINGS = (
    Setting(
        "leadsAT.query",
        TEXT,
        "buyer-country IN (AUT) AND classification-cpv IN ({cpv}) AND form-type IN (competition)",
        "Tender search query",
        "TED expert-search query of leadsAT; {cpv} is replaced by the CPV codes. The same CPV codes "
        "performed in Vienna (NUTS AT13) and the publication date are added by leadsAT.",
        ("leadsAT",),
        check_not_empty,
    ),
    Setting(
        "leadsAT.cpv",
        TEXT,
        "72000000 48000000",
        "Tender CPV codes",
        "CPV codes leadsAT searches, separated by spaces (a code includes its sub-codes): "
        "72000000 IT services, 48000000 software.",
        ("leadsAT",),
        check_cpv_codes,
    ),
    Setting(
        "leadsAT.keywords",
        TEXT,
        "Java, .NET, Cloud, Azure, AWS, SAP, Data, Daten, KI, AI, Banking, DORA, Wartung, Softwareentwicklung",
        "Tender keywords",
        "Comma-separated words (German and English); a tender's score is how many of them its title has.",
        ("leadsAT",),
        check_optional_text,
    ),
    Setting(
        "leadsAT.recipients",
        TEXT,
        "",
        "Tender draft recipients",
        "Filled in as the To of leadsAT's Outlook draft, separated by ; - empty: fill them in yourself.",
        ("leadsAT",),
        check_optional_emails,
    ),
    Setting(
        "leadsAT.lookbackDays",
        NUMBER,
        3,
        "Tender lookback days",
        "leadsAT searches tenders published in the last this many days; ones already in a draft are left out.",
        ("leadsAT",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "leadsAT.emptyDraft",
        CHOICE_OR_TEXT,
        "off",
        "Draft when no tenders",
        "on: leadsAT makes a one-line 'no new tenders' draft when it finds nothing new; off: no draft.",
        ("leadsAT",),
        check_on_off,
        choices=("off", "on"),
    ),
    Setting(
        "leadsAT.model",
        TEXT,
        "sonnet",
        "Tender summary model",
        "The Claude model that writes leadsAT's Summary column (sonnet, haiku or opus); one call per 15 tenders.",
        ("leadsAT",),
        check_not_empty,
    ),
    Setting(
        "leadsAT.sources",
        TEXT,
        "ted national",
        "Tender sources",
        "Where leadsAT looks for tenders: ted (EU-wide TED notices) and national (Austrian notices from the "
        "Kerndatenquellen listed on data.gv.at), separated by spaces.",
        ("leadsAT",),
        check_lead_sources,
    ),
    Setting(
        "leadsAT.goNoGoScore",
        NUMBER,
        2,
        "Go/no-go from score",
        "Tenders with at least this score get an AI go/no-go: Claude reads their public documents and rates "
        "the fit against the skills matrix. 0 turns it off.",
        ("leadsAT",),
        check_whole_number,
        minimum=0,
    ),
    Setting(
        "leadsAT.skillsFile",
        TEXT,
        "",
        "Skills matrix file",
        "The team's skills matrix (YAML) for the go/no-go; empty means leadsAT-skills.yml in the "
        "~/.boring-stuff folder. Keep it outside the repository.",
        ("leadsAT",),
        check_optional_text,
    ),
    Setting(
        "leadsAT.aiMonthlyCapUsd",
        NUMBER,
        10,
        "AI cost cap (USD a month)",
        "leadsAT makes no more Claude calls in a month once they cost this many US dollars, as the Claude "
        "CLI reports them (an estimate on a subscription). 0 means no calls.",
        ("leadsAT",),
        check_whole_number,
        minimum=0,
    ),
    Setting(
        "leadsAT.awardsDay",
        CHOICE_OR_TEXT,
        "monday",
        "Award report day",
        "The weekday of the weekly 'Summary awards for AT' draft (top winners of the last 12 months), made by "
        "the first daily run on or after that day each week; off: no report.",
        ("leadsAT",),
        check_weekday_or_off,
        choices=("off", *WEEKDAYS),
    ),
    Setting(
        "leadsAT.time",
        TIME,
        "08:00:00",
        "Tender draft time",
        "When Windows Task Scheduler runs leadsAT each day (HH:MM:00); a run missed while the PC was off "
        "happens at the next logon or unlock. Apply with boring-setup leadsAT.",
        ("leadsAT",),
        check_schedule_time,
    ),
)

LEADS_SK_SETTINGS = (
    Setting(
        "leadsSK.query",
        TEXT,
        "(buyer-country IN (SVK) OR place-of-performance IN (SVK)) AND classification-cpv IN ({cpv})"
        " AND form-type IN (competition)",
        "SK tender search query",
        "TED expert-search query of leadsSK; {cpv} is replaced by the CPV codes. The same CPV codes "
        "performed in Bratislava (NUTS SK01) and the publication date are added by leadsSK.",
        ("leadsSK",),
        check_not_empty,
    ),
    Setting(
        "leadsSK.cpv",
        TEXT,
        "72000000 48000000",
        "SK tender CPV codes",
        "CPV codes leadsSK searches, separated by spaces (a code includes its sub-codes): "
        "72000000 IT services, 48000000 software.",
        ("leadsSK",),
        check_cpv_codes,
    ),
    Setting(
        "leadsSK.keywords",
        TEXT,
        "Java, .NET, Cloud, Azure, AWS, SAP, Data, AI, Python, DevOps, Banking, DORA, softvér, softvéru, vývoj, "
        "údržba, údržby, dáta, dát, umelá inteligencia, informačný systém",
        "SK tender keywords",
        "Comma-separated words (Slovak and English); a tender's score is how many of them its title has.",
        ("leadsSK",),
        check_optional_text,
    ),
    Setting(
        "leadsSK.recipients",
        TEXT,
        "",
        "SK tender draft recipients",
        "Filled in as the To of leadsSK's Outlook draft, separated by ; - empty: fill them in yourself.",
        ("leadsSK",),
        check_optional_emails,
    ),
    Setting(
        "leadsSK.lookbackDays",
        NUMBER,
        3,
        "SK tender lookback days",
        "leadsSK searches tenders published in the last this many days; ones already in a draft are left out.",
        ("leadsSK",),
        check_positive_whole_number,
        minimum=1,
    ),
    Setting(
        "leadsSK.emptyDraft",
        CHOICE_OR_TEXT,
        "off",
        "SK draft when no tenders",
        "on: leadsSK makes a one-line 'no new tenders' draft when it finds nothing new; off: no draft.",
        ("leadsSK",),
        check_on_off,
        choices=("off", "on"),
    ),
    Setting(
        "leadsSK.sources",
        TEXT,
        "ted national",
        "SK tender sources",
        "Where leadsSK looks for tenders: ted (EU-wide TED notices) and national (Slovak notices from the "
        "Vestník verejného obstarávania, open data on data.slovensko.sk), separated by spaces.",
        ("leadsSK",),
        check_lead_sources,
    ),
    Setting(
        "leadsSK.awardsDay",
        CHOICE_OR_TEXT,
        "monday",
        "SK award report day",
        "The weekday of the weekly 'Summary awards for SK' draft (top winners of the last 12 months), made by "
        "the first daily run on or after that day each week; off: no report.",
        ("leadsSK",),
        check_weekday_or_off,
        choices=("off", *WEEKDAYS),
    ),
    Setting(
        "leadsSK.time",
        TIME,
        "08:05:00",
        "SK tender draft time",
        "When Windows Task Scheduler runs leadsSK each day (HH:MM:00); a run missed while the PC was off "
        "happens at the next logon or unlock. Apply with boring-setup leadsSK.",
        ("leadsSK",),
        check_schedule_time,
    ),
)

LEADS_ESA_SETTINGS = (
    Setting(
        "leadsESA.keywords",
        TEXT,
        "software, AI, artificial intelligence, machine learning, cloud, data platform, data processing, web, "
        "portal, DevOps, cyber, IT infrastructure, Java, .NET, Python, Azure, AWS",
        "ESA tender keywords",
        "Comma-separated words; an ESA item's score is how many of them its title or description has. Avoid "
        "words with another meaning in space projects (front-end, architecture).",
        ("leadsESA",),
        check_optional_text,
    ),
    Setting(
        "leadsESA.countries",
        TEXT,
        "AT, SK",
        "ESA tender countries",
        "Two-letter codes, separated by commas: leadsESA keeps the open competitions open to one of them "
        "(calls for proposals without a country list are kept and marked 'not stated').",
        ("leadsESA",),
        check_country_codes,
    ),
    Setting(
        "leadsESA.minScore",
        NUMBER,
        1,
        "ESA tender minimum score",
        "ESA has no CPV codes: leadsESA drafts only items with at least this many keywords (0: every open item).",
        ("leadsESA",),
        check_whole_number,
    ),
    Setting(
        "leadsESA.recipients",
        TEXT,
        "",
        "ESA tender draft recipients",
        "Filled in as the To of leadsESA's Outlook draft, separated by ; - empty: fill them in yourself.",
        ("leadsESA",),
        check_optional_emails,
    ),
    Setting(
        "leadsESA.emptyDraft",
        CHOICE_OR_TEXT,
        "off",
        "ESA draft when no items",
        "on: leadsESA makes a one-line 'nothing new' draft when it finds nothing new; off: no draft.",
        ("leadsESA",),
        check_on_off,
        choices=("off", "on"),
    ),
    Setting(
        "leadsESA.time",
        TIME,
        "08:10:00",
        "ESA tender draft time",
        "When Windows Task Scheduler runs leadsESA each day (HH:MM:00); a run missed while the PC was off "
        "happens at the next logon or unlock. Apply with boring-setup leadsESA.",
        ("leadsESA",),
        check_schedule_time,
    ),
)

SETTINGS = SETTINGS + VOCAB_SETTINGS + LEADS_SETTINGS + LEADS_SK_SETTINGS + LEADS_ESA_SETTINGS

BY_KEY = {setting.key: setting for setting in SETTINGS}


def all_settings():
    """Every setting: Boring Stuff's own, then those of the addons."""
    return SETTINGS + load_addons().settings()


def setting(key):
    """The registered setting `key` - a KeyError for a key the registry
    doesn't know, so a typo can't silently read nothing. Addons are loaded
    only for a key that isn't Boring Stuff's own."""
    if key in BY_KEY:
        return BY_KEY[key]
    for candidate in load_addons().settings():
        if candidate.key == key:
            return candidate
    raise KeyError(f"'{key}' is not in the settings registry (core/configuration/settings.py).")


def read(config, key):
    """The value of `key` in a loaded config, or the setting's default if
    it's missing (never prompted for, never written back)."""
    node = config
    for part in setting(key).path:
        if not isinstance(node, dict) or part not in node or node[part] is None:
            return setting(key).default
        node = node[part]
    return node
