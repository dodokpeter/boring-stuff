# Addons (issue #190): what an installed addon adds to Boring Stuff, and that
# one that doesn't work, or takes a name in use, is skipped. The addon is the
# example in examples/hello-addon, "installed" by putting it on sys.path with
# the metadata an installation would write.

import shutil
import sys
from importlib import metadata
from pathlib import Path

import pytest

from cases.devs import batch, boring_setup
from cases.gui.boring_admin.model import ConfigModel
from core import addons, policy
from core.configuration import settings

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "hello-addon"
REAL_LOOKUP = addons.installed_entries


@pytest.fixture
def install_example(tmp_path, monkeypatch):
    """install(extra="", package="hello_addon") installs the example, with
    `extra` code added to its addon.py."""
    monkeypatch.setattr(addons, "installed_entries", REAL_LOOKUP)
    imported = set(sys.modules)

    def install(extra="", package="hello_addon"):
        site = tmp_path / f"site-{package}"
        shutil.copytree(EXAMPLE / "hello_addon", site / package)
        with (site / package / "addon.py").open("a", encoding="utf-8", newline="\n") as file:
            file.write(extra)
        name = package.replace("_", "-")
        info = site / f"{package}-0.1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 0.1.0\n", encoding="utf-8")
        (info / "entry_points.txt").write_text(
            f"[console_scripts]\n{name} = {package}.hello:main\n\n"
            f"[gui_scripts]\n{name}-window = {package}.hello:main\n\n"
            f"[boring_stuff.addons]\nhello = {package}.addon:ADDON\n",
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(str(site))
        addons.forget_loaded()

    yield install
    for module in set(sys.modules) - imported:
        if module.split(".")[0].endswith("_addon"):
            del sys.modules[module]


def write_config(home, text):
    (home / ".boring-stuff").mkdir(exist_ok=True)
    (home / ".boring-stuff" / "BoringStuff.yml").write_text(text, encoding="utf-8")


def problem_of(name="hello-addon"):
    loaded = addons.load_addons(warn=False)
    assert name not in loaded.addons
    return loaded.problems[name]


# --- an addon that works -------------------------------------------------------------


def test_its_commands_are_boring_stuff_commands(install_example):
    assert "hello-addon" not in policy.installed_commands()
    install_example()

    commands = policy.installed_commands()

    assert commands["hello-addon"] == "hello_addon.hello:main"
    assert "yt" in commands
    assert policy.command_description(commands["hello-addon"]) == "Print a greeting."
    assert "hello-addon-window" in policy.windowed_commands()
    assert "hello-addon" not in policy.windowed_commands()


def test_listing_the_commands_does_not_load_the_addon(install_example):
    install_example("raise RuntimeError('loaded')\n")

    assert "hello-addon" in policy.installed_commands()
    assert settings.setting("cloud.folder").key == "cloud.folder"
    assert addons._loaded is None


def test_the_command_reads_its_setting(install_example, isolated_usage_stats, capsys):
    install_example()
    from hello_addon import hello

    hello.main(["Peter"])
    write_config(isolated_usage_stats, "helloAddon:\n  greeting: Ahoj\n")
    hello.main(["Peter"])

    assert capsys.readouterr().out == "Hello, Peter!\nAhoj, Peter!\n"


def test_the_command_can_be_switched_off(install_example, isolated_usage_stats, capsys):
    install_example()
    write_config(isolated_usage_stats, "policy:\n  disabled:\n  - hello-addon\n")
    from hello_addon import hello

    with pytest.raises(SystemExit):
        hello.main([])

    assert "hello-addon: not allowed to run on this device" in capsys.readouterr().err


def test_the_command_can_have_a_hotkey(install_example):
    with pytest.raises(ValueError, match="not a Boring Stuff command"):
        settings.check_hotkeys({"hello-addon": "^!h"})
    install_example()

    settings.check_hotkeys({"hello-addon": "^!h"})


def test_boring_admin_shows_its_settings_in_their_own_section(install_example, tmp_path):
    install_example()
    path = tmp_path / "BoringStuff.yml"
    path.write_text("helloAddon:\n  greeting: Ahoj\n", encoding="utf-8")

    model = ConfigModel(path)

    assert model.sections()[-1] == "Hello addon"
    assert [entry.key for entry in model.section_entries("Hello addon")] == ["helloAddon.greeting"]
    assert model.value("helloAddon.greeting") == "Ahoj"
    model.set_text("helloAddon.greeting", "")
    assert model.error("helloAddon.greeting")


def test_a_section_without_a_title_is_called_by_its_key(install_example, tmp_path):
    install_example("ADDON = Addon(settings=ADDON.settings)\n")
    path = tmp_path / "BoringStuff.yml"
    path.write_text("", encoding="utf-8")

    assert ConfigModel(path).sections()[-1] == "helloAddon"


def test_boring_setup_runs_its_target(install_example, monkeypatch, capsys):
    install_example("ADDON = Addon(setup_targets={'hello': lambda argv: print('setup', argv)})\n")
    monkeypatch.setattr(boring_setup.sys, "platform", "win32")

    boring_setup.main(["hello"])
    boring_setup.main(["hello", "--uninstall"])

    assert capsys.readouterr().out == "setup []\nsetup ['--uninstall']\n"


def test_batch_never_runs_its_commands(install_example):
    install_example()

    assert isinstance(batch.resolve_line("hello-addon"), batch.Refused)
    assert "hello-addon" not in batch.queueable_commands()


# --- an addon that is skipped ----------------------------------------------------------


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ("raise RuntimeError('boom')\n", "RuntimeError: boom"),
        ("raise SystemExit(3)\n", "SystemExit: 3"),
        ("import no_such_module\n", "No module named"),
        ("ADDON = {}\n", "not a core.addons.Addon"),
        ("ADDON = Addon(settings=('x',))\n", "is not a Setting"),
        ("ADDON = Addon(settings=ADDON.settings * 2)\n", "'helloAddon.greeting' already exists"),
        ("ADDON = Addon(settings=(Setting('cloud', TEXT, '', '', '', ()),))\n", "'cloud' already exists"),
        ("ADDON = Addon(settings=(Setting('cloud.folder.x', TEXT, '', '', '', ()),))\n", "already exists"),
        ("ADDON = Addon(settings=(Setting('a.b', TEXT, '', '', '', (), check_not_empty),))\n", "must not be empty"),
        ("ADDON = Addon(sections={'cloud': 'Mine'})\n", "the section 'cloud' already exists"),
        ("ADDON = Addon(sections={'nothing': 'Mine'})\n", "has no settings"),
        ("ADDON = Addon(setup_targets={'taskbar': print})\n", "target 'taskbar' already exists"),
        ("ADDON = Addon(setup_targets={'batch': print})\n", "target 'batch' already exists"),
        ("ADDON = Addon(setup_targets={'mine': 'x'})\n", "is not a function"),
        ("from core.configuration.settings import setting\nsetting('helloAddon.greeting')\n", "KeyError"),
    ],
)
def test_an_addon_that_does_not_fit_is_skipped(install_example, extra, reason):
    install_example(extra)

    assert reason in problem_of()
    assert settings.all_settings() == settings.SETTINGS


def test_a_broken_addon_does_not_break_the_others(install_example, capsys):
    install_example("raise RuntimeError('boom')\n", package="broken_addon")
    install_example()

    keys = [setting.key for setting in settings.all_settings()]

    assert "helloAddon.greeting" in keys and "cloud.folder" in keys
    assert capsys.readouterr().err == "Addon broken-addon skipped - RuntimeError: boom\n"
    settings.all_settings()
    assert capsys.readouterr().err == ""  # reported once


def test_the_second_addon_with_the_same_setting_is_skipped(install_example):
    install_example()
    install_example(package="hello2_addon")

    assert "'helloAddon.greeting' already exists" in problem_of("hello2-addon")
    assert "hello-addon" in addons.load_addons().addons


def test_a_description_that_can_not_be_read_is_empty(install_example, tmp_path):
    install_example()
    (tmp_path / "site-hello_addon" / "hello_addon" / "__init__.py").write_text("raise RuntimeError\n", encoding="utf-8")

    assert policy.command_description("hello_addon.hello:main") == ""


def test_the_example_announces_itself_as_documented():
    assert addons.GROUP == "boring_stuff.addons"
    assert f'[project.entry-points."{addons.GROUP}"]' in (EXAMPLE / "pyproject.toml").read_text(encoding="utf-8")
    assert metadata.distribution(addons.DISTRIBUTION).name == "boring-stuff"
