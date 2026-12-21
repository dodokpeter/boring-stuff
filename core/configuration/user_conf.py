# The single config file, ~/.boring-stuff/BoringStuff.yml. Read and written
# with ruamel.yaml in round-trip mode, so comments, key order and blank lines
# survive every write - from a command persisting a prompted value, from
# Boring admin, or from a hand edit (issue #97). Which keys exist, with their
# defaults and checks, is in core/configuration/settings.py.

import io
import os
import tempfile
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from core.console.inputs import ask_string_value

DEFAULT_CONFIG_NAME = "BoringStuff.yml"


def yaml_handler():
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 4096  # never wrap long values such as paths and URLs
    yaml.indent(mapping=2, sequence=2, offset=0)  # the layout PyYAML wrote
    return yaml


class MissingConfigError(Exception):
    """Raised by load_config_value when a required value couldn't be
    obtained - no terminal was attached to prompt for it, or the user
    cancelled the prompt."""


def config_directory():
    return Path.home() / ".boring-stuff"


def create_config_path(config_name):
    config_name = config_name or DEFAULT_CONFIG_NAME
    directory = config_directory()
    directory.mkdir(parents=True, exist_ok=True)
    config_path = directory / config_name
    if not config_path.is_file():
        config_path.write_text(f"# This is config file: {config_name}\napp: boring-stuff\n", encoding="utf-8")
    return config_path


def load_config(config_name):
    """The config as a dict (a ruamel CommentedMap, which also carries the
    file's comments), e.g. config['wallpaper']['directory']. Pass it back to
    save_config() to keep the comments."""
    config_path = create_config_path(config_name)
    with open(config_path, "r", encoding="utf-8") as yaml_file:
        data = yaml_handler().load(yaml_file)
    return CommentedMap() if data is None else data


def write_atomically(path, text):
    """Write to a temporary file beside `path`, then replace `path` with it,
    so a crash mid-write never leaves a half-written config."""
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def dump_yaml(obj):
    stream = io.StringIO()
    yaml_handler().dump(obj, stream)
    return stream.getvalue()


def save_config(config_name, obj):
    """Write `obj` - ideally the object load_config() returned, so its
    comments are kept - atomically."""
    write_atomically(create_config_path(config_name), dump_yaml(obj))


def load_config_value(config_name, message, default, *config_keys, validate=None):
    """Look up a (possibly nested) config value by a path of keys - e.g.
    `load_config_value(None, "Wallpaper directory", None, "wallpaper", "directory")`
    for `config['wallpaper']['directory']`. If missing, prompts for it
    (`default=None` makes it required - see ask_string_value) and persists
    it back into the config so it's only asked once.

    `validate`, if given, is called with the typed answer; it should raise
    ValueError (whose message is shown) to reject the answer and re-prompt.

    Raises MissingConfigError if the value couldn't be obtained - no
    terminal attached (EOFError) or the prompt was cancelled
    (KeyboardInterrupt)."""
    if not config_keys:
        raise ValueError("load_config_value requires at least one config key")

    config = load_config(config_name)
    node = config
    for key in config_keys[:-1]:
        if not isinstance(node.get(key), dict):
            node[key] = CommentedMap()  # missing, or a section whose keys are all commented out (None)
        node = node[key]
    last_key = config_keys[-1]

    value = node.get(last_key)
    if value is not None:
        return value

    while True:
        try:
            value = ask_string_value(message, default)
        except EOFError as e:
            raise MissingConfigError(f"{message} is not configured, and no terminal is attached to ask for it.") from e
        except KeyboardInterrupt as e:
            raise MissingConfigError(f"Cancelled - {message} is still not configured.") from e

        if validate is None:
            break
        try:
            validate(value)
            break
        except ValueError as e:
            print(e)

    node[last_key] = value
    save_config(config_name, config)
    return value
