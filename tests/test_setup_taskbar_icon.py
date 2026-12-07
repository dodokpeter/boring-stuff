import pytest

pytest.importorskip("win32com.shell.shell")

from pathlib import Path

from PIL import Image

from cases.devs.taskbar import setup_taskbar_icon
from core.wrappers import command_path, wrapper_path


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    data_dir = tmp_path / ".boring-stuff"
    monkeypatch.setattr(setup_taskbar_icon, "DATA_DIR", data_dir)
    monkeypatch.setattr(setup_taskbar_icon, "ICON_PATH", data_dir / "boring.ico")
    monkeypatch.setattr(setup_taskbar_icon, "SHORTCUT_PATH", data_dir / "Boring.lnk")
    monkeypatch.setattr(setup_taskbar_icon, "PINNED_SHORTCUT_PATH", tmp_path / "TaskBar" / "Boring.lnk")
    # Never touch the real "BoringStuff.Launcher" app id - that's the one
    # registered against the user's actual pinned taskbar icon.
    monkeypatch.setattr(setup_taskbar_icon, "APP_ID", "BoringStuff.Test")
    return data_dir


def test_generate_icon_creates_multi_size_ico():
    setup_taskbar_icon.generate_icon()

    icon_path = setup_taskbar_icon.ICON_PATH
    assert icon_path.exists()
    with Image.open(icon_path) as img:
        assert set(img.info.get("sizes", [])) >= {(16, 16), (32, 32), (48, 48), (256, 256)}


def test_make_link_targets_cmd_with_the_right_bat_and_workdir():
    setup_taskbar_icon.generate_icon()
    link = setup_taskbar_icon.make_link("run_b64d.bat")

    path, _find_data = link.GetPath(0)
    assert path.lower() == setup_taskbar_icon.CMD_EXE.lower()
    assert link.GetArguments() == f'/c "{wrapper_path("run_b64d.bat")}"'
    assert link.GetWorkingDirectory() == str(Path.home())


def test_make_link_sets_description_as_hover_tooltip():
    setup_taskbar_icon.generate_icon()
    link = setup_taskbar_icon.make_link("run_background.bat", description="background")

    assert link.GetDescription() == "background"


def test_tasks_includes_email_extract():
    bat_names = [bat_name for _title, bat_name, _description in setup_taskbar_icon.TASKS]
    assert "run_email_extract.bat" in bat_names


def test_make_task_collection_builds_one_link_per_entry():
    # IObjectArray.GetAt(index, IID) segfaults in this pywin32 environment
    # (reproduced outside pytest too), so - like register_jump_list below -
    # this only checks what can safely be introspected: the item count.
    # Each entry's link content (path/args/description/title) is covered by
    # make_link's and set_title's own tests above.
    setup_taskbar_icon.generate_icon()
    array = setup_taskbar_icon.make_task_collection(
        [
            ("Pretty-print", "run_json_pretty.bat", "json-pretty"),
            ("Minify", "run_json_minify.bat", "json-pretty -m"),
        ]
    )

    assert array.GetCount() == 2


def test_create_main_shortcut_writes_lnk_with_app_id():
    import win32com.propsys.propsys as propsys
    import win32com.propsys.pscon as pscon
    import win32com.shell.shellcon as shellcon

    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()

    shortcut_path = setup_taskbar_icon.SHORTCUT_PATH
    assert shortcut_path.exists()

    store = propsys.SHGetPropertyStoreFromParsingName(
        str(shortcut_path), None, shellcon.GPS_DEFAULT, propsys.IID_IPropertyStore
    )
    app_id = store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()
    assert app_id == "BoringStuff.Test"


def test_register_jump_list_runs_without_error():
    # Exercises the real ICustomDestinationList COM calls, isolated under
    # the "BoringStuff.Test" app id from the fixture above - this cannot
    # affect the real pinned icon's Jump List. There's no supported way to
    # read a Jump List's registered tasks back via COM to assert against,
    # so this is a smoke test: it passes if no COM error is raised.
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()

    setup_taskbar_icon.register_jump_list()


def test_uninstall_removes_shortcut_and_icon_files():
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()
    assert setup_taskbar_icon.ICON_PATH.exists()
    assert setup_taskbar_icon.SHORTCUT_PATH.exists()

    setup_taskbar_icon.uninstall()

    assert not setup_taskbar_icon.ICON_PATH.exists()
    assert not setup_taskbar_icon.SHORTCUT_PATH.exists()


def test_uninstall_does_not_touch_boringstuff_yml(isolated_paths):
    isolated_paths.mkdir(parents=True, exist_ok=True)
    config_file = isolated_paths / "BoringStuff.yml"
    config_file.write_text("app: boring-stuff\n", encoding="utf-8")

    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()

    setup_taskbar_icon.uninstall()

    assert config_file.exists()


def test_uninstall_runs_without_error_when_nothing_was_installed():
    # Safe to call even if setup was never run - no files to delete, and
    # DeleteList on an app id with no registered Jump List is a no-op.
    setup_taskbar_icon.uninstall()


def test_main_uninstall_flag_calls_uninstall(monkeypatch):
    called = []
    monkeypatch.setattr(setup_taskbar_icon, "uninstall", lambda: called.append(True))

    setup_taskbar_icon.main(["--uninstall"])

    assert called == [True]


def test_the_windows_come_first_boring_admin_then_text_actions():
    assert setup_taskbar_icon.TASKS[:2] == [
        ("Boring admin", "boring-admin.exe", "boring-admin"),
        ("Text actions", "text-actions.exe", "text-actions"),
    ]


def test_make_link_runs_an_exe_directly_without_cmd():
    setup_taskbar_icon.generate_icon()
    link = setup_taskbar_icon.make_link("boring-admin.exe", description="boring-admin")

    path, _find_data = link.GetPath(0)
    assert path.lower() == str(command_path("boring-admin")).lower()
    assert link.GetArguments() == ""
    assert link.GetDescription() == "boring-admin"


def test_every_task_bat_has_a_launcher():
    launchers = {wrapper.file_name for wrapper in setup_taskbar_icon.WRAPPERS}
    for _title, target, _tip in setup_taskbar_icon.TASKS:
        assert target.endswith(".exe") or target in launchers, target
    assert "run_clipsave.bat" in launchers


def test_needed_commands_cover_the_launchers_and_boring_admin():
    needed = setup_taskbar_icon.needed_commands()

    assert {"clipsave", "b64d", "json-pretty", "email-extract", "boring-admin", "text-actions"} <= set(needed)


def test_main_writes_the_launchers_and_uninstall_removes_them(monkeypatch):
    monkeypatch.setattr(setup_taskbar_icon, "register_jump_list", lambda: None)

    setup_taskbar_icon.main([])

    text = wrapper_path("run_json_minify.bat").read_text(encoding="oem")
    assert f'"{command_path("json-pretty")}" -m' in text
    assert "title Boring - json-pretty -m" in text

    setup_taskbar_icon.uninstall()

    assert not wrapper_path("run_json_minify.bat").exists()


def test_setup_stops_when_a_command_is_not_installed(monkeypatch, capsys):
    monkeypatch.setattr(setup_taskbar_icon, "missing_commands", lambda names: ["boring-admin"])

    with pytest.raises(SystemExit) as stopped:
        setup_taskbar_icon.main([])

    assert stopped.value.code == 1
    assert "Not installed: boring-admin" in capsys.readouterr().out
    assert not setup_taskbar_icon.SHORTCUT_PATH.exists()


def test_a_pinned_copy_with_our_app_id_is_updated(monkeypatch, tmp_path):
    install = {"folder": tmp_path / "old-install"}
    monkeypatch.setattr(setup_taskbar_icon, "wrapper_path", lambda name: install["folder"] / name)
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()
    pinned = setup_taskbar_icon.PINNED_SHORTCUT_PATH
    pinned.parent.mkdir(parents=True)
    pinned.write_bytes(setup_taskbar_icon.SHORTCUT_PATH.read_bytes())  # pinned, then reinstalled
    install["folder"] = tmp_path / "new-install"
    setup_taskbar_icon.create_main_shortcut()  # the re-run
    assert pinned.read_bytes() != setup_taskbar_icon.SHORTCUT_PATH.read_bytes()

    assert setup_taskbar_icon.refresh_pinned_shortcut() is True
    assert pinned.read_bytes() == setup_taskbar_icon.SHORTCUT_PATH.read_bytes()


def test_nothing_pinned_nothing_updated():
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()

    assert setup_taskbar_icon.refresh_pinned_shortcut() is False
    assert not setup_taskbar_icon.PINNED_SHORTCUT_PATH.exists()


def test_another_apps_pinned_shortcut_is_left_alone(monkeypatch):
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()  # app id BoringStuff.Test
    pinned = setup_taskbar_icon.PINNED_SHORTCUT_PATH
    pinned.parent.mkdir(parents=True)
    pinned.write_bytes(setup_taskbar_icon.SHORTCUT_PATH.read_bytes())
    monkeypatch.setattr(setup_taskbar_icon, "APP_ID", "Someone.Else")

    assert setup_taskbar_icon.refresh_pinned_shortcut() is False


# --- hotkeys in the titles (issue #112) ---


def test_a_task_shows_its_commands_hotkey():
    hotkeys = {"boring-admin": "^!b", "b64d": "^!d", "json-pretty": "^!j"}

    assert setup_taskbar_icon.task_title("Boring admin", "boring-admin", hotkeys) == "Boring admin (Ctrl+Alt+B)"
    assert setup_taskbar_icon.task_title("Text actions", "text-actions", {"text-actions": "^!t"}) == (
        "Text actions (Ctrl+Alt+T)"
    )
    assert setup_taskbar_icon.task_title("Decode base64 (b64d)", "b64d", hotkeys) == "Decode base64 (b64d, Ctrl+Alt+D)"
    assert setup_taskbar_icon.task_title("Minify JSON", "json-pretty -m", hotkeys) == "Minify JSON"
    assert setup_taskbar_icon.task_title("Set background", "background", hotkeys) == "Set background"


def test_the_jump_list_gets_the_titles_with_hotkeys(monkeypatch, isolated_paths):
    isolated_paths.mkdir(parents=True, exist_ok=True)
    (isolated_paths / "BoringStuff.yml").write_text('hotkeys:\n  b64d: "^!d"\n', encoding="utf-8")
    (isolated_paths / "boring-stuff.ahk").write_text("; script", encoding="utf-8")
    entries = []
    real = setup_taskbar_icon.make_task_collection
    monkeypatch.setattr(setup_taskbar_icon, "make_task_collection", lambda given: entries.extend(given) or real(given))

    setup_taskbar_icon.register_jump_list()

    titles = [title for title, _target, _tip in entries]
    assert "Decode base64 (b64d, Ctrl+Alt+D)" in titles
    assert "Encode base64 (b64e)" in titles
