# Boring admin - the logic behind the window, kept apart from the widgets so
# it can be tested without a display (issue #98).
#
# It works on ~/.boring-stuff/BoringStuff.yml through ruamel.yaml in
# round-trip mode (see core/configuration/user_conf.py):
#   - values are changed in the loaded CommentedMap, so ruamel keeps the
#     comments around them;
#   - notes (the YAML comments of a key) are read from the file text: the
#     comment lines right above the key plus a comment at the end of its
#     line. On save, every key's note is checked in the written text and
#     rewritten where it differs - an edited note, or a comment ruamel
#     dropped (deleting a key drops the comment stored with it, which can be
#     the next key's). An edited note is written as "# ..." lines above the
#     key; an unchanged one is written back exactly as it was.

import copy
import hashlib
import shutil
from dataclasses import dataclass

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from core.addons import load_addons
from core.configuration import settings as registry
from core.configuration.user_conf import create_config_path, dump_yaml, write_atomically, yaml_handler

BACKUP_SUFFIX = ".bak"

SECTION_TITLES = {
    "cloud": "Cloud",
    "summarizator": "Summarizator",
    "wallpaper": "Wallpaper",
    "splitfiles": "Split files",
    "daterename": "Date rename",
    "shrink": "Shrink",
    "outlook": "Outlook",
    "batch": "Batch",
    "policy": "Commands",
    "hotkeys": "Hotkeys",
    "me": "Me",
    "vocab": "Vocabulary",
    "leadsAT": "Tender leads (AT)",
    "leadsSK": "Tender leads (SK)",
    "leadsESA": "Tender leads (ESA)",
}
OTHER = "Other"


def section_title(setting):
    """The title of the section `setting` is in. An addon names its own
    sections; one it gave no title is called by its key."""
    section = setting.path[0]
    return SECTION_TITLES.get(section) or load_addons().sections().get(section, section)


class ExternalChangeError(Exception):
    """The file changed on disk since it was loaded."""


class InvalidValuesError(Exception):
    """Save refused while some values are invalid."""


@dataclass
class Entry:
    key: str  # dotted path
    path: tuple
    section: str
    label: str
    description: str
    type: str
    setting: object = None  # the registry Setting; None for an "Other" key

    @property
    def registered(self):
        return self.setting is not None


# --- notes (YAML comments) in the file text ---------------------------------------


def comment_start(line):
    """Index of a '#' that starts a comment on a YAML line (outside quotes,
    at the line start or after whitespace), or -1."""
    quote = None
    for i, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"" and (i == 0 or line[i - 1] in " :[{,-"):
            quote = char
        elif char == "#" and (i == 0 or line[i - 1] in " \t"):
            return i
    return -1


def comment_text(line):
    text = line.strip()[1:]
    return text[1:] if text.startswith(" ") else text


@dataclass(frozen=True)
class Note:
    above: tuple = ()  # full comment lines above the key, as written
    eol: str = None  # the end-of-line comment as written, with the spaces before it ("   # ...")

    @property
    def text(self):
        """What the window shows: every comment line, without '# '."""
        lines = [comment_text(line) for line in self.above]
        if self.eol:
            lines.append(comment_text(self.eol.strip()))
        return "\n".join(lines)

    @classmethod
    def from_text(cls, text, indent):
        lines = [line.rstrip() for line in text.strip("\n").split("\n")] if text.strip() else []
        return cls(tuple(f"{' ' * indent}# {line}".rstrip() for line in lines), None)


def key_lines(data, prefix=()):
    """(path, line index) of every mapping key in a loaded document."""
    found = []
    if isinstance(data, CommentedMap):
        for key in data:
            path = (*prefix, str(key))
            line, _col = data.lc.key(key)
            found.append((path, line))
            found.extend(key_lines(data[key], path))
    return found


def read_note(lines, index):
    above = []
    i = index - 1
    while i >= 0 and lines[i].strip().startswith("#"):
        above.insert(0, lines[i])
        i -= 1
    line = lines[index]
    start = comment_start(line)
    eol = line[len(line[:start].rstrip()) :].rstrip() if start > 0 and line[:start].strip() else None
    return Note(tuple(above), eol)


def read_notes(text):
    data = yaml_handler().load(text) if text.strip() else None
    lines = text.split("\n")
    return {path: read_note(lines, index) for path, index in key_lines(data)}


def apply_notes(text, wanted):
    """Rewrite the notes in `text` (a dumped document) that differ from
    `wanted` - {path: Note}. Keys not in `wanted` are left alone."""
    for _attempt in range(len(wanted) + 1):
        data = yaml_handler().load(text) if text.strip() else None
        lines = text.split("\n")
        for path, index in sorted(key_lines(data), key=lambda item: -item[1]):
            if path not in wanted:
                continue
            current, note = read_note(lines, index), wanted[path]
            if current == note:
                continue
            line = lines[index]
            start = comment_start(line)
            if current.eol:
                line = line[:start].rstrip()
            if note.eol:
                line += note.eol
            first = index - len(current.above)
            lines[first : index + 1] = [*note.above, line]
            text = "\n".join(lines)
            break  # line numbers moved - read the document again
        else:
            return text
    return text


# --- the model -----------------------------------------------------------------------


def walk_leaves(data, prefix=()):
    """(path, value) of every non-mapping value."""
    for key, value in data.items():
        path = (*prefix, str(key))
        if isinstance(value, dict):
            yield from walk_leaves(value, path)
        else:
            yield path, value


def repeated_rows(keys, what):
    """The message for row keys that appear more than once, or None: rows
    with one key would collapse into one entry and the others be lost."""
    seen, repeated = set(), []
    for key in keys:
        if key in seen and key not in repeated:
            repeated.append(key)
        seen.add(key)
    if not repeated:
        return None
    names = ", ".join(key or "(empty)" for key in repeated)
    return f"Two rows have the same {what}: {names} - keep one row each."


def to_plain(value):
    if isinstance(value, dict):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_plain(v) for v in value]
    return value


def to_yaml(value):
    if isinstance(value, dict):
        node = CommentedMap()
        for k, v in value.items():
            node[k] = to_yaml(v)
        return node
    if isinstance(value, list):
        return CommentedSeq(to_yaml(v) for v in value)
    return value


class ConfigModel:
    def __init__(self, path=None):
        self.path = create_config_path(None) if path is None else path
        self.load()

    # --- loading ---

    def load(self):
        self.text = self.path.read_text(encoding="utf-8")
        self.digest = hashlib.sha256(self.text.encode("utf-8")).hexdigest()
        data = yaml_handler().load(self.text) if self.text.strip() else None
        self.data = CommentedMap() if data is None else data
        self.original_notes = read_notes(self.text)
        self.original_values = {entry.key: self.stored(entry) for entry in self.build_entries()}
        self.values = dict(self.original_values)  # key -> value, or MISSING
        self.notes = {}  # key -> edited note text
        self.row_problems = {}  # key -> what is wrong with a row editor's rows (issue #156)
        self.problem_rows = {}  # key -> those rows, so a re-rendered card shows them all
        self.entries = self.build_entries()

    def build_entries(self):
        entries = [
            Entry(s.key, s.path, section_title(s), s.label, s.description, s.type, s) for s in registry.all_settings()
        ]
        registered = [s.path for s in registry.all_settings()]
        for path, value in walk_leaves(self.data):
            if any(path[: len(known)] == known for known in registered):
                continue  # a registered key, or inside one (a hotkey, a language)
            kind = registry.NUMBER if isinstance(value, int) and not isinstance(value, bool) else registry.TEXT
            if isinstance(value, (list, bool)) or value is None:
                kind = "readonly"
            entries.append(Entry(".".join(path), path, OTHER, ".".join(path), "Not in the settings registry.", kind))
        return entries

    def entry(self, key):
        return next(entry for entry in self.entries if entry.key == key)

    def sections(self):
        order = [*dict.fromkeys(section_title(s) for s in registry.all_settings())]
        if any(entry.section == OTHER for entry in self.entries):
            order.append(OTHER)
        return order

    def section_entries(self, section):
        return [entry for entry in self.entries if entry.section == section]

    def search(self, text):
        needle = text.strip().lower()
        return [entry for entry in self.entries if needle in f"{entry.label} {entry.key} {entry.description}".lower()]

    # --- values ---

    def stored(self, entry):
        node = self.data
        for part in entry.path:
            if not isinstance(node, dict) or part not in node:
                return MISSING
            node = node[part]
        return to_plain(node)

    def is_set(self, key):
        return self.values[key] is not MISSING

    def value(self, key):
        """The current value, or the default for an unset registry key."""
        value = self.values[key]
        if value is MISSING:
            entry = self.entry(key)
            return copy.deepcopy(entry.setting.default) if entry.registered else None
        return value

    def set_text(self, key, text):
        """Set a value from what was typed; a number type is converted when
        it can be (otherwise kept as typed, and reported as invalid)."""
        entry = self.entry(key)
        if entry.type == "readonly":
            raise ValueError(f"{key} can't be edited here - edit the YAML file.")
        value = text
        if entry.type == registry.NUMBER:
            try:
                value = int(text.strip())
            except ValueError:
                value = text
        self.values[key] = value

    def set_value(self, key, value):
        """Set a structured value (URL groups)."""
        self.values[key] = to_plain(value)

    def set_command_allowed(self, command, allowed, key="policy.disabled"):
        """Switch `command` on or off on this device (issue #103). With
        nothing switched off the key leaves the file - everything is allowed
        by default."""
        disabled = [name for name in self.value(key) if name != command]
        if not allowed:
            disabled = sorted({*disabled, command})
        if disabled:
            self.values[key] = disabled
        else:
            self.reset(key)

    def set_row_problem(self, key, message, rows=()):
        """What is wrong with the rows a row editor shows for `key` that its
        value can't show - two rows with one key collapse into one entry.
        The rows - (key, value) pairs - are kept with it: the value has lost
        one of them, and a card built again (another section, a search)
        must still show every row. None clears both. A problem blocks
        saving like an invalid value."""
        if message:
            self.row_problems[key] = message
            self.problem_rows[key] = list(rows)
        else:
            self.row_problems.pop(key, None)
            self.problem_rows.pop(key, None)

    def reset(self, key):
        """Back to the default: the key is removed from the file."""
        if not self.entry(key).registered:
            raise ValueError("Only registry settings have a default to reset to.")
        self.values[key] = MISSING
        self.row_problems.pop(key, None)
        self.problem_rows.pop(key, None)
        self.notes.pop(key, None)  # the note goes with the key

    def error(self, key):
        """The check's message for the current value, or None."""
        entry = self.entry(key)
        if not entry.registered:
            return None
        if key in self.row_problems:
            return self.row_problems[key]
        if self.values[key] is MISSING:
            return "Required - not set yet." if entry.setting.required else None
        try:
            entry.setting.validate(self.values[key])
        except ValueError as problem:
            return str(problem)
        return None

    def errors(self):
        """Errors of the values changed in this session - these block saving.
        A value already in the file (a folder on a disconnected drive) or an
        unset required key is shown on its card, but doesn't block saving
        other changes."""
        return {
            key: message
            for key in self.values
            if (
                key in self.row_problems
                or (self.values[key] != self.original_values[key] and self.values[key] is not MISSING)
            )
            and (message := self.error(key))
        }

    # --- notes ---

    def note(self, key):
        if key in self.notes:
            return self.notes[key]
        original = self.original_notes.get(self.entry(key).path)
        return original.text if original else ""

    def set_note(self, key, text):
        """A note is a YAML comment, so it needs the key to be in the file."""
        if not self.is_set(key):
            raise ValueError(f"{key} is not in the file - set a value before adding a note.")
        self.notes[key] = text.strip("\n")

    # --- changes ---

    def changed(self, key):
        return self.values[key] != self.original_values[key] or (
            key in self.notes and self.notes[key] != (self.original_notes.get(self.entry(key).path) or Note()).text
        )

    def changed_keys(self):
        return [key for key in self.values if self.changed(key)]

    @property
    def dirty(self):
        return bool(self.changed_keys())

    def section_state(self, section):
        """'invalid', 'changed' or None - for the dot beside a section."""
        keys = [entry.key for entry in self.section_entries(section)]
        if any(self.error(key) for key in keys):
            return "invalid"
        if any(self.changed(key) for key in keys):
            return "changed"
        return None

    # --- saving ---

    def changed_on_disk(self):
        current = self.path.read_text(encoding="utf-8") if self.path.exists() else ""
        return hashlib.sha256(current.encode("utf-8")).hexdigest() != self.digest

    def render(self):
        """The text the file would get."""
        data = copy.deepcopy(self.data)
        for entry in self.entries:
            key = entry.key
            if not self.changed(key) or self.values[key] == self.original_values[key]:
                continue
            if self.values[key] is MISSING:
                remove_path(data, entry.path)
            else:
                set_path(data, entry.path, to_yaml(self.values[key]))
        text = dump_yaml(data) if data else ""

        wanted = dict(self.original_notes)
        for key, note_text in self.notes.items():
            path = self.entry(key).path
            original = self.original_notes.get(path)
            if original is not None and note_text == original.text:
                continue
            wanted[path] = Note.from_text(note_text, indent=2 * (len(path) - 1))
        return apply_notes(text, wanted)

    def save(self, overwrite=False):
        """Write the changes: refuses invalid values, and a file changed on
        disk unless `overwrite`. The previous file is kept as .bak."""
        if self.errors():
            raise InvalidValuesError(f"{len(self.errors())} invalid value(s) - fix them first.")
        if not overwrite and self.changed_on_disk():
            raise ExternalChangeError(f"{self.path.name} was changed by another program since it was opened.")
        text = self.render()
        if self.path.exists():
            shutil.copy2(self.path, self.path.with_name(self.path.name + BACKUP_SUFFIX))
        write_atomically(self.path, text)
        self.load()


class _Missing:
    def __repr__(self):
        return "MISSING"

    def __deepcopy__(self, memo):
        return self


MISSING = _Missing()


def set_path(data, path, value):
    node = data
    for part in path[:-1]:
        if not isinstance(node.get(part), dict):
            node[part] = CommentedMap()
        node = node[part]
    node[path[-1]] = value


def remove_path(data, path):
    """Remove the key, then any section left empty by it."""
    parents = [data]
    for part in path[:-1]:
        node = parents[-1].get(part)
        if not isinstance(node, dict):
            return
        parents.append(node)
    parents[-1].pop(path[-1], None)
    for depth in range(len(path) - 1, 0, -1):
        if not parents[depth]:
            parents[depth - 1].pop(path[depth - 1], None)
