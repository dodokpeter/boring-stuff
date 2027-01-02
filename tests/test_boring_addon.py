# boring-addon (issue #190): add, update, list, remove and sync, with real
# git repositories in tmp_path. uv is faked: nothing is installed.

import shutil
import subprocess
from pathlib import Path

import pytest

from cases.devs import boring_addon
from cases.devs.boring_addon import AddonError

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "hello-addon"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(folder, *arguments):
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    subprocess.run(["git", "-C", str(folder), *identity, *arguments], check=True, capture_output=True)


def commit(folder, message="change"):
    git(folder, "add", "-A")
    git(folder, "commit", "-m", message)


@pytest.fixture
def uv(monkeypatch):
    """What uv was asked to do. `works` says if it installs; `problem`, a text
    or a function(source, the names of what is loaded), why one doesn't load."""

    class Uv:
        works = True
        problem = None
        calls = []

    fake = Uv()
    fake.calls = []
    fake.installed = {}

    def install(sources):
        fake.calls.append(["install", *(source.name for source in sources)])
        works = fake.works(sources) if callable(fake.works) else fake.works
        if works:
            fake.installed.update({source.package: source for source in sources})
        return works

    def uninstall(package):
        fake.calls.append(["uninstall", package])
        fake.installed.pop(package, None)

    def load_state(without=""):
        loaded = {package: source for package, source in fake.installed.items() if package != without}
        found = {
            package: fake.problem(source, set(loaded)) if callable(fake.problem) else fake.problem
            for package, source in loaded.items()
        }
        problems = {package: problem for package, problem in found.items() if problem}
        return boring_addon.LoadState(set(loaded) - set(problems), problems)

    monkeypatch.setattr(boring_addon, "install", install)
    monkeypatch.setattr(boring_addon, "uninstall", uninstall)
    monkeypatch.setattr(boring_addon, "load_state", load_state)
    return fake


@pytest.fixture
def clone(tmp_path, monkeypatch, uv):
    """A stand-in for the clone of Boring Stuff."""
    root = tmp_path / "boring stuff"
    (root / ".git").mkdir(parents=True)
    (root / "uv.lock").touch()
    monkeypatch.setattr(boring_addon, "ROOT", root)
    return root


@pytest.fixture
def repository(tmp_path):
    """repository(name) makes a git repository with an addon of that name."""

    def make(name="hello-addon", replace=()):
        folder = tmp_path / "remotes" / name
        shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "build"))
        project = folder / "pyproject.toml"
        text = project.read_text(encoding="utf-8").replace("hello-addon", name)
        for old, new in replace:
            assert old in text
            text = text.replace(old, new)
        project.write_text(text, encoding="utf-8")
        git(folder.parent, "init", "-b", "main", str(folder))
        commit(folder, "first")
        return folder

    return make


def run(*arguments):
    with pytest.raises(SystemExit) as stopped:
        boring_addon.main([str(argument) for argument in arguments])
    return stopped.value.code


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr("builtins.input", lambda question: asked.append(question) or text)
    return asked


# --- add ------------------------------------------------------------------------------


def test_add_clones_and_installs_after_a_yes(clone, repository, uv, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")

    assert run("add", repository()) == 0

    assert (clone / "addons" / "hello-addon" / "hello_addon" / "addon.py").is_file()
    assert uv.calls == [["install", "hello-addon"]]
    assert asked == ["Install it? [y/N]: "]
    assert "runs with your rights" in capsys.readouterr().out


def test_add_without_a_yes_leaves_nothing(clone, repository, uv, monkeypatch, capsys):
    answer(monkeypatch, "")

    assert run("add", repository()) == 1

    assert list((clone / "addons").iterdir()) == []
    assert uv.calls == []
    assert "nothing was added" in capsys.readouterr().err


def test_add_that_uv_can_not_install_leaves_nothing(clone, repository, uv):
    uv.works = False

    assert run("add", "-y", repository()) == 1

    assert list((clone / "addons").iterdir()) == []


def test_add_of_an_addon_that_does_not_load_is_undone(clone, repository, uv, capsys):
    uv.problem = "RuntimeError: boom"

    assert run("add", "-y", repository()) == 1

    assert uv.calls == [["install", "hello-addon"], ["uninstall", "hello-addon"]]
    assert list((clone / "addons").iterdir()) == []
    assert "doesn't load: RuntimeError: boom" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("hello-addon = ", "YT = ", "these commands already exist: YT"),
        ("hello-addon = ", '"../evil" = ', "can't be a command name"),
        ('name = "hello-addon"', 'name = "Boring_Stuff"', "is already installed"),
        ('name = "hello-addon"', 'name = "requests"', "is already installed"),
        ("hello_addon.hello:main", "cases.webs.yt:main", "named like one of Boring Stuff's own"),
        ("boring_stuff.addons", "something.else", "is not an addon"),
        ("dependencies = []", 'dynamic = ["scripts"]', "not as dynamic"),
        ("[project]", "[project", "Can't read the pyproject.toml"),
    ],
)
def test_add_refuses_what_does_not_fit_before_asking(clone, repository, uv, capsys, old, new, reason):
    assert run("add", repository(replace=[(old, new)])) == 1

    assert reason in capsys.readouterr().err
    assert uv.calls == []
    assert list((clone / "addons").iterdir()) == []


def test_add_refuses_a_command_of_another_addon_that_is_not_installed_now(clone, repository, uv, capsys):
    run("add", "-y", repository())
    other = repository("other", replace=[('other = "', 'Hello-Addon = "')])

    assert run("add", "-y", other) == 1

    assert "these commands already exist: Hello-Addon" in capsys.readouterr().err


def test_adding_the_same_address_again_only_installs_it(clone, repository, uv, capsys):
    source = repository()
    run("add", "-y", source)

    assert run("add", source) == 0

    assert "already added" in capsys.readouterr().out
    assert uv.calls == [["install", "hello-addon"]] * 2


def boring_stuff_gets_the_command(monkeypatch, command):
    real = boring_addon.taken_commands
    monkeypatch.setattr(boring_addon, "taken_commands", lambda package: real(package) | {command})


@pytest.mark.parametrize("action", ["add", "update"])
def test_an_addon_that_no_longer_fits_is_not_installed_with_another(clone, repository, uv, monkeypatch, capsys, action):
    run("add", "-y", repository())
    other = repository("other")
    if action == "update":
        run("add", "-y", other)
    boring_stuff_gets_the_command(monkeypatch, "hello-addon")
    uv.calls.clear()

    assert run(*(("add", "-y", other) if action == "add" else ("update", "other"))) == 0

    assert uv.calls == [["install", "other"]]
    assert "Not installed again - hello-addon: these commands already exist" in capsys.readouterr().err


def the_first_one_wins(source, loaded):
    """my-scripts and a-mail have the same setting; a-mail loads first."""
    clash = source.name == "my-scripts" and "a-mail" in loaded
    return "the setting 'mail.sender' already exists" if clash else None


@pytest.mark.parametrize("after_uv_sync", [False, True])
def test_add_is_undone_when_it_stops_another_addon(clone, repository, uv, capsys, after_uv_sync):
    uv.problem = the_first_one_wins
    run("add", "-y", repository("my-scripts"))
    if after_uv_sync:
        uv.installed.clear()

    assert run("add", "-y", repository("a-mail")) == 1

    assert uv.calls[-1] == ["uninstall", "a-mail"]
    assert not (clone / "addons" / "a-mail").exists()
    assert "the addon my-scripts doesn't load with it: the setting 'mail.sender'" in capsys.readouterr().err


def test_add_is_not_blamed_for_an_addon_that_never_loads(clone, repository, uv):
    run("add", "-y", repository("my-scripts"))
    uv.problem = lambda source, _loaded: "boom" if source.name == "my-scripts" else None
    uv.installed.clear()  # so its problem is not known before

    assert run("add", "-y", repository("a-mail")) == 0


def test_add_refuses_a_folder_that_is_something_else(clone, repository, capsys):
    (clone / "addons" / "hello-addon").mkdir(parents=True)

    assert run("add", "-y", repository()) == 1

    assert "already exists" in capsys.readouterr().err


def test_an_address_is_never_an_option_of_git(clone, tmp_path):
    assert run("add", "-y", "--", "--upload-pack=touch x/addon") == 1

    assert not (clone / "addons" / "addon").exists()


@pytest.mark.parametrize(
    ("address", "name"),
    [
        ("https://github.com/me/my-scripts.git", "my-scripts"),
        ("https://github.com/me/my-scripts/", "my-scripts"),
        ("git@github.com:my-scripts.git", "my-scripts"),
        (r"C:\repos\my-scripts", "my-scripts"),
    ],
)
def test_the_name_comes_from_the_address(address, name):
    assert boring_addon.clone_name(address) == name


@pytest.mark.parametrize("address", ["", "https://github.com/me/..", "x/.git", "x/-rf"])
def test_an_address_without_a_usable_name(address):
    with pytest.raises(AddonError):
        boring_addon.clone_name(address)


def test_a_token_in_the_address_is_not_shown():
    assert boring_addon.shown_address("https://me:secret@example.com/a.git") == "https://example.com/a.git"


def test_addons_need_a_clone(clone, capsys):
    (clone / "uv.lock").unlink()

    assert run("list") == 1

    assert "git clone" in capsys.readouterr().err


# --- update ---------------------------------------------------------------------------


def test_update_pulls_and_installs(clone, repository, uv, capsys):
    source = repository()
    run("add", "-y", source)
    (source / "new.txt").write_text("x", encoding="utf-8")
    commit(source, "second")

    assert run("update") == 0

    assert (clone / "addons" / "hello-addon" / "new.txt").is_file()
    assert uv.calls == [["install", "hello-addon"]] * 2
    assert "second" in capsys.readouterr().out


def test_update_without_changes_installs_again(clone, repository, uv, capsys):
    run("add", "-y", repository())

    assert run("update", "hello-addon") == 0

    assert uv.calls == [["install", "hello-addon"]] * 2
    assert "up to date" in capsys.readouterr().out


def test_update_without_changes_reports_an_addon_that_does_not_load(clone, repository, uv, capsys):
    run("add", "-y", repository())
    uv.problem = "boom"

    assert run("update") == 1

    captured = capsys.readouterr()
    assert "up to date" not in captured.out
    assert "it doesn't load: boom" in captured.err


def test_an_update_that_stops_another_addon_goes_back(clone, repository, uv, capsys):
    source = repository("a-mail")
    run("add", "-y", source)
    run("add", "-y", repository("my-scripts"))
    (source / "clash.txt").write_text("x", encoding="utf-8")
    commit(source, "second")
    folder = clone / "addons" / "a-mail"
    uv.problem = lambda one, loaded: the_first_one_wins(one, loaded) if (folder / "clash.txt").exists() else None

    assert run("update", "a-mail") == 1

    assert not (folder / "clash.txt").exists()
    assert "The old version is back" in capsys.readouterr().err


def test_an_old_clash_does_not_block_an_update(clone, repository, uv):
    source = repository("a-mail")
    run("add", "-y", source)
    run("add", "-y", repository("my-scripts"))
    uv.problem = the_first_one_wins
    (source / "new.txt").write_text("x", encoding="utf-8")
    commit(source, "second")

    assert run("update", "a-mail") == 0

    assert (clone / "addons" / "a-mail" / "new.txt").exists()


def test_an_old_version_that_uv_can_not_install_is_not_called_back(clone, repository, uv, capsys):
    source = repository()
    run("add", "-y", source)
    (source / "bad.txt").write_text("x", encoding="utf-8")
    commit(source, "second")
    uv.works = False

    assert run("update") == 1

    assert not (clone / "addons" / "hello-addon" / "bad.txt").exists()
    error = capsys.readouterr().err
    assert "The old version is back" not in error
    assert "boring-addon sync" in error


def test_an_update_that_does_not_load_goes_back(clone, repository, uv, capsys):
    source = repository()
    run("add", "-y", source)
    (source / "bad.txt").write_text("x", encoding="utf-8")
    commit(source, "second")
    folder = clone / "addons" / "hello-addon"
    uv.problem = lambda _source, _loaded: "boom" if (folder / "bad.txt").exists() else None

    assert run("update") == 1

    assert not (folder / "bad.txt").exists()
    assert "The old version is back" in capsys.readouterr().err


def test_update_of_an_unknown_addon(clone, capsys):
    assert run("update", "nothing") == 1

    assert "There is no addon 'nothing'" in capsys.readouterr().err


def test_a_folder_without_git_never_uses_the_repository_around_it(clone):
    folder = clone / "addons" / "by-hand"
    folder.mkdir(parents=True)

    with pytest.raises(AddonError, match="not a git clone"):
        boring_addon.git(folder, "status")


# --- list and sync --------------------------------------------------------------------


def test_list_shows_the_commands_and_what_is_not_installed(clone, repository, capsys):
    run("add", "-y", repository())
    capsys.readouterr()

    assert run("list") == 0

    output = capsys.readouterr().out
    assert "hello-addon 0.1.0  (not installed" in output
    assert "\n  hello-addon" in output


def test_sync_installs_the_others_when_one_fails(clone, repository, uv, capsys):
    run("add", "-y", repository())
    run("add", "-y", repository("other"))
    uv.calls.clear()
    uv.works = lambda sources: all(source.name != "other" for source in sources)

    assert run("sync") == 1

    assert uv.calls == [
        ["install", "hello-addon", "other"],
        ["install", "hello-addon"],
        ["install", "hello-addon", "other"],
    ]
    captured = capsys.readouterr()
    assert "Installed hello-addon." in captured.out
    assert "other: uv couldn't install it" in captured.err


def test_sync_reports_a_folder_that_is_not_an_addon(clone, uv, capsys):
    (clone / "addons" / "notes").mkdir(parents=True)

    assert run("sync") == 1

    assert "notes is not an addon" in capsys.readouterr().err
    assert uv.calls == []


def test_sync_without_addons(clone, capsys):
    assert run("sync") == 0

    assert "No addons." in capsys.readouterr().out


# --- remove ---------------------------------------------------------------------------


def test_remove_deletes_the_clone_after_a_yes(clone, repository, monkeypatch):
    run("add", "-y", repository())
    asked = answer(monkeypatch, "y")

    assert run("remove", "hello-addon") == 0

    assert not (clone / "addons" / "hello-addon").exists()
    assert "Uninstall hello-addon and delete" in asked[0]


def test_remove_without_a_yes_keeps_everything(clone, repository, monkeypatch, uv):
    run("add", "-y", repository())
    answer(monkeypatch, "n")

    assert run("remove", "hello-addon") == 1

    assert (clone / "addons" / "hello-addon").is_dir()
    assert ["uninstall", "hello-addon"] not in uv.calls


@pytest.mark.parametrize("work", ["not committed", "stashed", "not pushed", "not pushed on another branch"])
def test_remove_refuses_to_lose_work(clone, repository, monkeypatch, capsys, work):
    run("add", "-y", repository())
    folder = clone / "addons" / "hello-addon"
    (folder / "work.txt").write_text("x", encoding="utf-8")
    if work == "stashed":
        git(folder, "stash", "--include-untracked")
    elif work == "not pushed":
        commit(folder)
    elif work == "not pushed on another branch":
        git(folder, "checkout", "-b", "idea")
        commit(folder)
        git(folder, "checkout", "main")
    monkeypatch.setattr("builtins.input", lambda _question: pytest.fail("asked although work would be lost"))

    assert run("remove", "hello-addon") == 1

    assert folder.is_dir()
    assert "nothing was removed" in capsys.readouterr().err


def test_remove_names_the_ignored_files(clone, repository, monkeypatch, capsys):
    run("add", "-y", repository())
    folder = clone / "addons" / "hello-addon"
    (folder / ".git" / "info" / "exclude").write_text(".env\n", encoding="utf-8")
    (folder / ".env").write_text("x", encoding="utf-8")
    (folder / "build").mkdir()
    (folder / "build" / "x").write_text("x", encoding="utf-8")
    answer(monkeypatch, "n")

    run("remove", "hello-addon")

    line = next(line for line in capsys.readouterr().out.splitlines() if "Git ignores" in line)
    assert line.endswith(": .env")


@pytest.fixture
def in_use(monkeypatch):
    """in_use(folder): it can't be deleted, only what is in it - as on Windows
    while a terminal is open in it. Returns a function that ends that."""
    real = boring_addon.os.rmdir
    held = set()

    def rmdir(path, *arguments, **options):
        # Where rmtree works with file descriptors it passes only a name.
        if Path(path).name in held:
            raise PermissionError(13, "in use", str(path))
        return real(path, *arguments, **options)

    monkeypatch.setattr(boring_addon.os, "rmdir", rmdir)

    def hold(name):
        held.add(name)
        return held.clear

    return hold


def test_remove_of_a_clone_that_is_in_use_can_be_finished_later(clone, repository, in_use, monkeypatch, capsys):
    run("add", "-y", repository())
    folder = clone / "addons" / "hello-addon"
    release = in_use("hello-addon")
    answer(monkeypatch, "y")

    assert run("remove", "hello-addon") == 1

    assert list(folder.iterdir()) == []
    assert "run: boring-addon remove hello-addon" in capsys.readouterr().err
    release()
    assert run("remove", "hello-addon") == 0
    assert not folder.exists()


def test_add_without_a_yes_while_the_clone_is_in_use(clone, repository, in_use, monkeypatch, capsys):
    in_use("hello-addon")
    answer(monkeypatch, "n")

    assert run("add", repository()) == 1

    error = capsys.readouterr().err
    assert "nothing was added" in error
    assert "run: boring-addon remove hello-addon" in error


# --- loading the addons in a new Python ---------------------------------------------------


def test_the_load_state_comes_from_a_new_python():
    state = boring_addon.load_state(without="nothing")

    assert state.crash is None
    source = boring_addon.Source(Path("x"), "not-there", "1", {})
    assert state.problem(source) == "it is not installed"


# --- what uv is asked to do -------------------------------------------------------------


def test_install_keeps_the_versions_of_boring_stuff(clone, monkeypatch):
    calls = []

    def fake_run(program, *arguments, hint, capture=True):
        arguments = [str(argument) for argument in arguments]
        if "--constraints" in arguments:
            constraints = Path(arguments[arguments.index("--constraints") + 1]).read_text(encoding="utf-8")
            calls.append((arguments[:2], constraints, arguments[-2:]))
        return subprocess.CompletedProcess([program], 0, "requests==2.34.2\n", "")

    monkeypatch.undo()  # the real install(), not the uv fixture's
    monkeypatch.setattr(boring_addon, "ROOT", clone)
    monkeypatch.setattr(boring_addon, "run", fake_run)
    source = boring_addon.Source(clone / "addons" / "x", "x", "1", {})

    assert boring_addon.install([source])

    assert calls == [(["pip", "install"], "requests==2.34.2\n", ["--editable", str(source.folder)])]


@pytest.mark.parametrize("action", ["install", "uninstall"])
def test_a_command_of_boring_stuff_that_uv_deletes_is_put_back(clone, tmp_path, monkeypatch, action):
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    shared, addons_own = scripts / "resize.exe", scripts / "hello.exe"
    shared.write_bytes(b"of Boring Stuff")
    addons_own.write_bytes(b"of the addon")

    def fake_run(program, *arguments, hint, capture=True):
        if "pip" in arguments:  # as uv does: the package's files go with it
            shared.unlink()
            addons_own.unlink()
        return subprocess.CompletedProcess([program], 0, "", "")

    commands = {"boring-stuff": {"resize", "yt"}, "x": {"resize", "hello"}}
    monkeypatch.undo()  # the real install() and uninstall(), not the uv fixture's
    monkeypatch.setattr(boring_addon, "ROOT", clone)
    monkeypatch.setattr(boring_addon, "run", fake_run)
    monkeypatch.setattr(boring_addon, "scripts_folder", lambda: scripts)
    monkeypatch.setattr(boring_addon, "commands_of", commands.__getitem__)

    if action == "install":
        assert boring_addon.install([boring_addon.Source(clone / "addons" / "x", "x", "1", {})])
    else:
        boring_addon.uninstall("x")

    assert shared.read_bytes() == b"of Boring Stuff"
    assert not addons_own.exists()
