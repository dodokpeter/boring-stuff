#! python3
# boring-addon - add commands from other repositories, yours or someone
# else's, to a git clone of Boring Stuff (issue #190).
#
# boring-addon add <repo address>   clone it into addons/ and install it
# boring-addon update [name]        pull and install the changes (default: all)
# boring-addon list                 the addons and their commands
# boring-addon remove <name>        uninstall it and delete its clone
# boring-addon sync                 install every addon in addons/ again
#
# An addon is a Python package in its own git repository, public or private
# (core/addons.py says how it announces itself). It is installed into the
# .venv of the clone, so its commands sit beside the others. addons/ is in
# .gitignore. An addon runs with your rights, like any program: add only
# ones you trust.
#
# A plain `uv sync` removes the addons from the .venv, though not from
# addons/. setup.ps1 installs them again; `uv run boring-addon sync` does it
# alone. An addon can't change the version of a package Boring Stuff uses:
# the versions in uv.lock are passed to uv as constraints.

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from core.addons import DISTRIBUTION, GROUP, installed_entries, load_addons
from core.console.inputs import confirm
from core.policy import command_description, ensure_allowed
from core.programs import ProgramNotFound, require_program
from core.stats import record_usage
from core.wrappers import scripts_folder

ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
OWN_PACKAGES = {"cases", "core", "tests"}
UV_HINT = "winget install astral-sh.uv"
GIT_HINT = "winget install Git.Git"
# Ignored files that installing or running an addon makes again.
REBUILT = re.compile(r"(^|/)([^/]+\.egg-info|__pycache__|build|\.venv|\.pytest_cache|\.ruff_cache)(/|$)")


class AddonError(Exception):
    """Something the user has to know - the message is shown as it is."""


@dataclass(frozen=True)
class Source:
    """An addon's clone, as its pyproject.toml describes it."""

    folder: Path
    package: str
    version: str
    commands: dict  # name -> "module:function"

    @property
    def name(self):
        return self.folder.name


# --- reading and checking an addon, without running any of its code -----------


def addons_folder():
    return ROOT / "addons"


def require_clone():
    if not (ROOT / ".git").exists() or not (ROOT / "uv.lock").is_file():
        raise AddonError("Addons need Boring Stuff as a git clone (INSTALL.md, step 2b) - this is another install.")


def normalized(package):
    """A package name the way pip compares them."""
    return re.sub(r"[-_.]+", "-", package).lower()


def read_source(folder):
    try:
        project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        package = project["name"]
        commands = {**project.get("scripts", {}), **project.get("gui-scripts", {})}
        targets = [*commands.values(), *project.get("entry-points", {}).get(GROUP, {}).values()]
        announced = GROUP in project.get("entry-points", {})
        dynamic = set(project.get("dynamic", []))
        if not all(isinstance(text, str) for text in (package, *targets)):
            raise TypeError("a name or an entry point is not text")
    except FileNotFoundError:
        raise AddonError(f"{folder.name} is not an addon: it has no pyproject.toml.") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise AddonError(f"Can't read the pyproject.toml of {folder.name}: {error}") from None
    if not announced:
        raise AddonError(f'{folder.name} is not an addon: its pyproject.toml has no entry point in "{GROUP}".')
    if dynamic & {"name", "scripts", "gui-scripts", "entry-points"}:
        raise AddonError(f"{folder.name} must list its name and commands in pyproject.toml, not as dynamic.")
    for command in commands:
        if not NAME.match(command):
            raise AddonError(f"{folder.name}: '{command}' can't be a command name.")
    for target in targets:
        if re.split(r"[.:]", target.strip())[0] in OWN_PACKAGES:
            raise AddonError(f"{folder.name}: '{target}' is in a package named like one of Boring Stuff's own.")
    return Source(folder, package, str(project.get("version", "")), commands)


def addon_folders():
    folder = addons_folder()
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.is_dir() and not path.name.startswith("."))


def read_sources():
    """(the addons in addons/, why the others can't be read)."""
    sources, problems = [], []
    for folder in addon_folders():
        try:
            sources.append(read_source(folder))
        except AddonError as error:
            problems.append(str(error))
    return sources, problems


def taken_commands(own_package):
    """The commands (lower case) already in the .venv that don't belong to
    `own_package`: replacing one of them would break it."""
    own, others = set(), set()
    for group in ("console_scripts", "gui_scripts"):
        for entry in metadata.entry_points(group=group):
            if entry.dist is not None:
                mine = normalized(entry.dist.name) == normalized(own_package)
                (own if mine else others).add(entry.name.lower())
    files = {path.stem.lower() if path.suffix.lower() == ".exe" else path.name.lower() for path in installed_files()}
    return others | (files - own)


def installed_files():
    folder = scripts_folder()
    return list(folder.iterdir()) if folder.is_dir() else []


def check_source(source, others):
    """Raise AddonError if `source` would replace a package or a command of
    Boring Stuff, its libraries or the addons in `others`."""
    package = normalized(source.package)
    addons = {normalized(entry.dist.name) for entry in installed_entries()}
    installed = {normalized(dist.name) for dist in metadata.distributions() if dist.name}
    if package == DISTRIBUTION or package in installed - addons:
        raise AddonError(f"{source.name}: a package named '{source.package}' is already installed.")
    taken = taken_commands(source.package)
    for other in others:
        if normalized(other.package) == package:
            raise AddonError(f"{source.name}: the addon {other.name} is the same package, '{source.package}'.")
        taken |= {command.lower() for command in other.commands}
    clashes = sorted(command for command in source.commands if command.lower() in taken)
    if clashes:
        raise AddonError(f"{source.name}: these commands already exist: {', '.join(clashes)}.")


def fitting(sources):
    """(the addons that can be installed together, why the others can't).
    One that fitted when it was added may not any more: Boring Stuff can have
    got a command with the same name since."""
    good, problems = [], []
    for source in sources:
        try:
            check_source(source, good)
            good.append(source)
        except AddonError as error:
            problems.append(str(error))
    return good, problems


# --- git and uv ---------------------------------------------------------------


def run(program, *arguments, hint, capture=True):
    """Run `program` in the clone of Boring Stuff. Without capture, its
    output goes to the terminal and it can ask for a password."""
    return subprocess.run(
        [require_program(program, hint), *map(str, arguments)],
        cwd=ROOT,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def git(folder, *arguments, capture=True):
    """git in an addon's own clone. The check matters: in a folder without
    .git, git would work on the clone of Boring Stuff around it."""
    if not (folder / ".git").exists():
        raise AddonError(f"{folder.name} is not a git clone.")
    return run("git", "-C", folder, *arguments, hint=GIT_HINT, capture=capture)


def git_output(folder, *arguments):
    result = git(folder, *arguments)
    if result.returncode != 0:
        raise AddonError(f"git {arguments[0]} failed in {folder.name}: {result.stderr.strip()}")
    return result.stdout.strip()


def shown_address(address):
    """The address without a user name or token in it."""
    return re.sub(r"(?<=://)[^/@]*@", "", address)


def clone_name(address):
    name = re.split(r"[\\/:]", address.strip().rstrip("\\/"))[-1].removesuffix(".git")
    if not NAME.match(name):
        raise AddonError(f"Can't tell the addon's name from '{shown_address(address)}'.")
    return name


def commands_of(package):
    """The commands (lower case) that the installed `package` has."""
    return {
        entry.name.lower()
        for group in ("console_scripts", "gui_scripts")
        for entry in metadata.entry_points(group=group)
        if entry.dist is not None and normalized(entry.dist.name) == normalized(package)
    }


@contextmanager
def boring_stuff_commands_kept(packages):
    """uv deletes a package's command files when it uninstalls it, also one
    that Boring Stuff has written over since: a command that it got after the
    addon did. Put those back. uv can't install Boring Stuff again here, as the
    boring-addon that is running can't be replaced on Windows."""
    shared = {command for package in packages for command in commands_of(package)} & commands_of(DISTRIBUTION)
    kept = [
        (path, path.read_bytes(), path.stat().st_mode)
        for path in installed_files()
        if (path.stem if path.suffix.lower() == ".exe" else path.name).lower() in shared
    ]
    try:
        yield
    finally:
        for path, content, mode in kept:
            if not path.exists():
                path.write_bytes(content)
                path.chmod(mode)


def install(sources):
    """Install the addons together, so uv finds versions that suit them all.
    False if it can't - then nothing was changed."""
    versions = run("uv", "export", "--frozen", "--no-hashes", "--no-emit-project", "--no-header", hint=UV_HINT)
    if versions.returncode != 0:
        raise AddonError(f"uv can't read uv.lock: {versions.stderr.strip()}")
    with tempfile.TemporaryDirectory() as folder:
        constraints = Path(folder) / "constraints.txt"
        constraints.write_text(versions.stdout, encoding="utf-8")
        arguments = [argument for source in sources for argument in ("--editable", source.folder)]
        # The old versions of the addons are uninstalled on the way.
        with boring_stuff_commands_kept([source.package for source in sources]):
            result = run(
                "uv", "pip", "install", "--python", sys.executable, "--constraints", constraints, *arguments,
                hint=UV_HINT, capture=False,
            )  # fmt: skip
    return result.returncode == 0


def uninstall(package):
    with boring_stuff_commands_kept([package]):
        result = run("uv", "pip", "uninstall", "--python", sys.executable, package, hint=UV_HINT)
    if result.returncode != 0:
        raise AddonError(f"uv can't uninstall {package}: {result.stderr.strip()}")


@dataclass
class LoadState:
    """How loading the installed addons went. The keys are normalized."""

    working: set
    problems: dict  # package -> why it was skipped
    crash: str | None = None  # Python itself stopped

    def problem(self, source):
        """Why `source` doesn't work, or None."""
        package = normalized(source.package)
        if self.crash or package in self.working:
            return self.crash
        return self.problems.get(package, "it is not installed")


def load_state(without=""):
    """Load the installed addons, except the package `without`. Done in a new
    Python: this one doesn't see what was installed after it started."""
    code = (
        "import json, sys; from core import addons; entries = addons.installed_entries(); "
        "addons.installed_entries = lambda: [entry for entry in entries if entry.dist.name != sys.argv[1]]; "
        "loaded = addons.load_addons(warn=False); "
        "print(json.dumps({'addons': list(loaded.addons), 'problems': loaded.problems}))"
    )
    names = [entry.dist.name for entry in installed_entries()]
    skipped = next((name for name in names if normalized(name) == normalized(without)), without)
    result = subprocess.run(
        [sys.executable, "-P", "-c", code, skipped],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    try:
        loaded = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return LoadState(set(), {}, (result.stderr.strip().splitlines() or ["Python stopped while loading it"])[-1])
    problems = {normalized(name): problem for name, problem in loaded["problems"].items()}
    return LoadState(set(map(normalized, loaded["addons"])), problems)


def problem_after_install(source, before):
    """What is wrong now that `source` is installed, or None. The addons load
    sorted by name, so a clash can also stop one that worked: `source` is to
    blame if that one loads without it, and it isn't an old problem."""
    now = load_state()
    if problem := now.problem(source):
        return f"it doesn't load: {problem}"
    new = {package: problem for package, problem in now.problems.items() if package not in before.problems}
    if new:
        alone = load_state(without=source.package).problems
        for package, problem in new.items():
            if package not in alone:
                return f"the addon {package} doesn't load with it: {problem}"
    return None


def delete_clone(folder):
    """Delete an addon's clone; git makes some of its files read-only. What
    another program uses can't be deleted; everything else is."""

    def retry(function, path, _error):
        try:
            os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
            function(path)
        except OSError:
            pass  # reported below

    shutil.rmtree(folder, onexc=retry)
    if not folder.exists():
        return
    advice = f"run: boring-addon remove {folder.name}" if holds_no_files(folder) else "delete that folder yourself"
    raise AddonError(
        f"{folder} couldn't be deleted completely: something is using it, a terminal open in it, say. "
        f"Close that, then {advice}."
    )


def holds_no_files(folder):
    return not any(files for _path, _folders, files in os.walk(folder))


# --- the commands ---------------------------------------------------------------


def print_commands(source):
    for command, target in sorted(source.commands.items()):
        description = command_description(target)
        print(f"  {command}" + (f" - {description}" if description else ""))


def add(address, yes=False):
    folder = addons_folder() / clone_name(address)
    if folder.exists():
        same = (folder / ".git").exists() and git(folder, "remote", "get-url", "origin").stdout.strip() == address
        if not same:
            raise AddonError(f"addons/{folder.name} already exists - remove it first, or update it.")
        print(f"{folder.name} is already added.")
        return sync()
    others, _problems = read_sources()
    folder.parent.mkdir(exist_ok=True)
    print(f"Cloning {shown_address(address)}", flush=True)  # before what git prints
    # Not `git()`: there is no clone yet. "--": an address is never an option.
    cloned = subprocess.run([require_program("git", GIT_HINT), "clone", "--", address, str(folder)])
    if cloned.returncode != 0:
        raise AddonError("git couldn't clone it - nothing was added.")
    installed = False
    try:
        source = read_source(folder)
        check_source(source, others)
        print(f"\n{source.name} ({source.package} {source.version}) adds these commands:")
        print("\n".join(f"  {command}" for command in sorted(source.commands)) or "  none")
        print("\nAn addon runs with your rights: it can read and change everything you can.")
        print(f"Look at its code first if you don't know who wrote it: {folder}")
        if not yes and not confirm("Install it?"):
            raise AddonError("Not installed - nothing was added.")
        others, left_out = fitting(others)
        print_left_out(left_out)
        before = load_state()
        if not install([*others, source]):
            raise AddonError("uv couldn't install it (see above) - nothing was added.")
        installed = True
        if problem := problem_after_install(source, before):
            raise AddonError(f"{source.name} was removed again: {problem}.")
    except BaseException:
        if installed:
            uninstall(source.package)
        try:
            delete_clone(folder)
        except AddonError as error:  # say both what went wrong and what is left
            print(error, file=sys.stderr)
        raise
    print(f"\nAdded {source.name}.")
    print_setup_hint()
    return 0


def print_left_out(problems):
    for problem in problems:
        print(f"Not installed again - {problem}", file=sys.stderr)


def print_setup_hint():
    print("Its settings are in Boring admin; boring-setup --help lists what can be set up.")


def update_one(source, others):
    """Pull and install one addon together with `others`. If the new version
    can't be used, the clone goes back to the old one. It is installed even
    if nothing was pulled: the last update may have stopped halfway."""
    folder = source.folder
    before = git_output(folder, "rev-parse", "HEAD")
    loaded_before = load_state()
    if git(folder, "pull", "--ff-only", capture=False).returncode != 0:
        raise AddonError(f"{source.name}: git pull failed (see above) - it stays as it was.")
    after = git_output(folder, "rev-parse", "HEAD")
    if before != after:
        print(git_output(folder, "log", "--oneline", f"{before}..{after}"))
    try:
        new = read_source(folder)
        check_source(new, others)
        if normalized(new.package) != normalized(source.package):
            raise AddonError(f"{source.name} is now the package '{new.package}' - remove it and add it again.")
        if not install([*fitting(others)[0], new]):
            raise AddonError(f"{source.name}: uv couldn't install it (see above).")
        if problem := problem_after_install(new, loaded_before):
            raise AddonError(f"{source.name}: {problem}.")
    except AddonError as error:
        if before == after:
            raise
        back = git(folder, "reset", "--keep", before)
        if back.returncode != 0:
            raise AddonError(f"{error} Going back to the old version failed too: {back.stderr.strip()}") from None
        good, problems = fitting([*others, source])
        if source not in good:
            raise AddonError(f"{error} The old version can't be installed either: {problems[-1]}") from None
        if not install(good):
            raise AddonError(
                f"{error} The old version's files are back, but uv couldn't install it (see above) - "
                "run: uv run boring-addon sync"
            ) from None
        raise AddonError(f"{error} The old version is back.") from None
    print(f"{source.name} is up to date." if before == after else f"Updated {source.name} {new.version}.")


def update(name=None):
    sources, problems = read_sources()
    chosen = [source for source in sources if name in (None, source.name)]
    if name is not None and not chosen:
        raise AddonError(next((text for text in problems if name in text), f"There is no addon '{name}'."))
    if not chosen and not problems:
        print("No addons.")
    failed = [] if name else problems
    for source in chosen:
        others = [other for other in read_sources()[0] if other.folder != source.folder]
        if name:  # without a name, each of them reports its own problem
            print_left_out(fitting(others)[1])
        try:
            update_one(source, others)
        except AddonError as error:
            failed.append(str(error))
    for text in failed:
        print(text, file=sys.stderr)
    return 1 if failed else 0


def sync():
    """Install every addon in addons/. One that can't be installed doesn't
    stop the others."""
    sources, failed = read_sources()
    good, problems = fitting(sources)
    failed += problems
    if good and not install(good):
        installed = []
        for source in good if len(good) > 1 else []:
            if install([*installed, source]):
                installed.append(source)
        failed += [f"{source.name}: uv couldn't install it (see above)." for source in good if source not in installed]
        good = installed
    state = load_state() if good else None
    for source in good:
        if problem := state.problem(source):
            failed.append(f"{source.name} doesn't load: {problem}.")
        else:
            print(f"Installed {source.name}.")
    for text in failed:
        print(text, file=sys.stderr)
    if not sources and not failed:
        print("No addons.")
    return 1 if failed else 0


def list_addons():
    sources, problems = read_sources()
    loaded = load_addons(warn=False)
    working = {normalized(package) for package in loaded.addons}
    broken = {normalized(package): problem for package, problem in loaded.problems.items()}
    for source in sources:
        package = normalized(source.package)
        if package in broken:
            state = f"doesn't load: {broken[package]}"
        elif package not in working:
            state = "not installed - run: uv run boring-addon sync"
        else:
            state = ""
        print(f"{source.name} {source.version}" + (f"  ({state})" if state else ""))
        if (source.folder / ".git").exists():
            address = git(source.folder, "remote", "get-url", "origin").stdout.strip()
            print(f"  from {shown_address(address)}" if address else "  no remote repository")
        print_commands(source)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not sources and not problems:
        print("No addons. Add one with: boring-addon add <repo address>")
    return 1 if problems else 0


def unsaved_work(folder):
    """What deleting the clone would lose, one line for each kind."""
    found = []
    if git_output(folder, "status", "--porcelain"):
        found.append("changes that are not committed")
    if git_output(folder, "stash", "list"):
        found.append("stashed changes")
    if git_output(folder, "log", "--oneline", "HEAD", "--branches", "--not", "--remotes"):
        found.append("commits that are not pushed")
    return found


def ignored_files(folder):
    """Files Git ignores (a .env, say) that nothing would make again."""
    lines = git_output(folder, "status", "--porcelain", "--ignored").splitlines()
    names = [line[3:].strip('"') for line in lines if line.startswith("!! ")]
    return [name for name in names if not REBUILT.search(name)]


def remove(name):
    folder = next((path for path in addon_folders() if path.name == name), None)
    if folder is None:
        raise AddonError(f"There is no addon '{name}'.")
    if holds_no_files(folder):  # left by a delete that couldn't finish
        delete_clone(folder)
        print(f"Removed the empty folder {folder}.")
        return 0
    if work := unsaved_work(folder):
        raise AddonError(
            f"{name} has {' and '.join(work)}, which deleting it would lose. "
            f"Push or discard that first; nothing was removed: {folder}"
        )
    try:
        package = read_source(folder).package
    except AddonError:
        package = None  # can't be read, so it can't be installed from here either
    installed = {normalized(entry.dist.name): entry.dist.name for entry in installed_entries()}
    package = installed.get(normalized(package)) if package else None
    targets = getattr(load_addons(warn=False).addons.get(package), "setup_targets", {})
    if targets:
        print("If you set these up, remove them first:")
        print("\n".join(f"  boring-setup {target} --uninstall" for target in targets))
    if ignored := ignored_files(folder):
        print(f"Git ignores these files, so they are not in the repository: {', '.join(ignored)}")
    if not confirm(f"Uninstall {name} and delete {folder}?"):
        print("Nothing was removed.")
        return 1
    if package:
        uninstall(package)
    delete_clone(folder)
    print(f"Removed {name}. Its settings stay in BoringStuff.yml.")
    return 0


def main(argv=None):
    ensure_allowed("boring-addon")
    record_usage("boring-addon")
    parser = argparse.ArgumentParser(description="Add commands from other repositories to Boring Stuff")
    actions = parser.add_subparsers(dest="action", required=True)
    adding = actions.add_parser("add", help="clone an addon into addons/ and install it")
    adding.add_argument("address", help="the address of its git repository")
    adding.add_argument("-y", "--yes", action="store_true", help="don't ask before installing")
    updating = actions.add_parser("update", help="pull and install the changes")
    updating.add_argument("name", nargs="?", help="one addon (default: all of them)")
    actions.add_parser("list", help="the addons and their commands")
    removing = actions.add_parser("remove", help="uninstall an addon and delete its clone")
    removing.add_argument("name")
    actions.add_parser("sync", help="install every addon in addons/ again")
    args = parser.parse_args(argv)
    try:
        require_clone()
        if args.action == "add":
            code = add(args.address, args.yes)
        elif args.action == "update":
            code = update(args.name)
        elif args.action == "list":
            code = list_addons()
        elif args.action == "remove":
            code = remove(args.name)
        else:
            code = sync()
    except (AddonError, ProgramNotFound) as error:
        print(error, file=sys.stderr)
        code = 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
