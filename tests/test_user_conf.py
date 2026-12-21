import pytest

from core.configuration import user_conf


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(user_conf.Path, "home", lambda: tmp_path)
    return tmp_path


def test_create_config_path_creates_directory_and_stub_file(isolated_home):
    path = user_conf.create_config_path(None)

    assert path == isolated_home / ".boring-stuff" / "BoringStuff.yml"
    assert path.exists()
    assert "app: boring-stuff" in path.read_text(encoding="utf-8")


def test_create_config_path_with_named_config(isolated_home):
    path = user_conf.create_config_path("other.yml")

    assert path == isolated_home / ".boring-stuff" / "other.yml"
    assert path.exists()


def test_load_config_reads_existing_values():
    user_conf.save_config(None, {"me": {"name": "Ada"}})

    assert user_conf.load_config(None) == {"me": {"name": "Ada"}}


def test_load_config_returns_empty_dict_for_blank_file(isolated_home):
    config_dir = isolated_home / ".boring-stuff"
    config_dir.mkdir()
    (config_dir / "BoringStuff.yml").write_text("", encoding="utf-8")

    assert user_conf.load_config(None) == {}


def test_load_config_value_returns_existing_value_without_prompting(monkeypatch):
    user_conf.save_config(None, {"greeting": "hi"})

    def fail_if_called(*args, **kwargs):
        raise AssertionError("should not prompt when value already exists")

    monkeypatch.setattr(user_conf, "ask_string_value", fail_if_called)

    assert user_conf.load_config_value(None, "Greeting?", "hello", "greeting") == "hi"


def test_load_config_value_prompts_and_persists_when_missing(monkeypatch):
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: "typed-value")

    result = user_conf.load_config_value(None, "Greeting?", "hello", "greeting")

    assert result == "typed-value"
    assert user_conf.load_config(None)["greeting"] == "typed-value"


def test_load_config_value_supports_a_nested_key_path(monkeypatch):
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: "C:/Pictures")

    result = user_conf.load_config_value(None, "Wallpaper directory?", None, "wallpaper", "directory")

    assert result == "C:/Pictures"
    assert user_conf.load_config(None)["wallpaper"]["directory"] == "C:/Pictures"


@pytest.mark.parametrize("section", ["cloud:\n", "cloud:\n  # folder: C:/Cloud\n", "cloud: ~\n"])
def test_load_config_value_asks_when_the_section_is_empty(monkeypatch, section):
    path = user_conf.create_config_path(None)
    path.write_text("app: boring-stuff\n" + section, encoding="utf-8")
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: "C:/Cloud")

    result = user_conf.load_config_value(None, "Cloud folder?", None, "cloud", "folder")

    assert result == "C:/Cloud"
    assert user_conf.load_config(None)["cloud"]["folder"] == "C:/Cloud"
    assert user_conf.load_config(None)["app"] == "boring-stuff"


def test_load_config_value_nested_returns_existing_without_prompting(monkeypatch):
    user_conf.save_config(None, {"wallpaper": {"directory": "C:/Existing"}})

    def fail_if_called(*args, **kwargs):
        raise AssertionError("should not prompt when value already exists")

    monkeypatch.setattr(user_conf, "ask_string_value", fail_if_called)

    result = user_conf.load_config_value(None, "Wallpaper directory?", None, "wallpaper", "directory")

    assert result == "C:/Existing"


def test_load_config_value_requires_at_least_one_key():
    with pytest.raises(ValueError):
        user_conf.load_config_value(None, "Value?", None)


def test_load_config_value_validate_rejects_then_accepts(monkeypatch):
    answers = iter(["bad", "good"])
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: next(answers))

    def validate(value):
        if value != "good":
            raise ValueError(f"'{value}' is not good")

    result = user_conf.load_config_value(None, "Value?", None, "key", validate=validate)

    assert result == "good"


def test_load_config_value_wraps_eof_error(monkeypatch):
    def raise_eof(message, default):
        raise EOFError()

    monkeypatch.setattr(user_conf, "ask_string_value", raise_eof)

    with pytest.raises(user_conf.MissingConfigError):
        user_conf.load_config_value(None, "Value?", None, "key")


def test_load_config_value_wraps_keyboard_interrupt(monkeypatch):
    def raise_interrupt(message, default):
        raise KeyboardInterrupt()

    monkeypatch.setattr(user_conf, "ask_string_value", raise_interrupt)

    with pytest.raises(user_conf.MissingConfigError):
        user_conf.load_config_value(None, "Value?", None, "key")


# --- round trip: comments, order and blank lines survive (issue #97) ------------

COMMENTED = """# Boring config - my notes
app: boring-stuff

summarizator:
  # Slovak summaries for work
  language: slovak
  maxParts: 80   # books can take 70 parts

wallpaper:
  directory: C:\\Users\\me\\Pictures   # the NAS copy
openwebs:
  init:
  - https://mail.google.com
  - https://calendar.google.com
"""


def write_config(isolated_home, text):
    config_dir = isolated_home / ".boring-stuff"
    config_dir.mkdir(exist_ok=True)
    path = config_dir / "BoringStuff.yml"
    path.write_text(text, encoding="utf-8")
    return path


def test_unchanged_config_is_written_back_byte_for_byte(isolated_home):
    path = write_config(isolated_home, COMMENTED)

    user_conf.save_config(None, user_conf.load_config(None))

    assert path.read_text(encoding="utf-8") == COMMENTED


def test_changing_a_value_keeps_every_comment_order_and_blank_line(isolated_home):
    path = write_config(isolated_home, COMMENTED)
    config = user_conf.load_config(None)

    config["summarizator"]["maxParts"] = 90
    user_conf.save_config(None, config)

    assert path.read_text(encoding="utf-8") == COMMENTED.replace("maxParts: 80 ", "maxParts: 90 ")


def test_a_prompted_value_is_persisted_without_losing_comments(isolated_home, monkeypatch):
    path = write_config(isolated_home, COMMENTED)
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: "https://x.example/feed.rss")

    user_conf.load_config_value(None, "Board?", None, "pinterest", "randomBoard")

    text = path.read_text(encoding="utf-8")
    assert text.startswith(COMMENTED)
    assert text[len(COMMENTED) :] == "pinterest:\n  randomBoard: https://x.example/feed.rss\n"


def test_the_generated_default_file_keeps_its_header_comment(isolated_home, monkeypatch):
    monkeypatch.setattr(user_conf, "ask_string_value", lambda message, default: "x")

    user_conf.load_config_value(None, "Value?", None, "key")

    text = user_conf.create_config_path(None).read_text(encoding="utf-8")
    assert text == "# This is config file: BoringStuff.yml\napp: boring-stuff\nkey: x\n"


def test_long_values_are_never_wrapped(isolated_home):
    long_path = "C:\\" + "\\".join(["folder"] * 40)
    user_conf.save_config(None, {"wallpaper": {"directory": long_path}})

    assert user_conf.load_config(None)["wallpaper"]["directory"] == long_path
    assert len(user_conf.create_config_path(None).read_text(encoding="utf-8").splitlines()) == 2


def test_a_failed_write_leaves_the_old_file_and_no_temporary_file(isolated_home, monkeypatch):
    path = write_config(isolated_home, COMMENTED)

    def locked(*args):
        raise OSError("locked")

    monkeypatch.setattr(user_conf.os, "replace", locked)

    with pytest.raises(OSError):
        user_conf.save_config(None, {"a": 1})

    assert path.read_text(encoding="utf-8") == COMMENTED
    assert [p.name for p in path.parent.iterdir()] == ["BoringStuff.yml"]


def test_loaded_config_behaves_like_a_dict(isolated_home):
    write_config(isolated_home, COMMENTED)

    config = user_conf.load_config(None)

    assert isinstance(config, dict)
    assert config["summarizator"] == {"language": "slovak", "maxParts": 80}
    assert config.get("missing") is None
