import pytest

pytest.importorskip("win32com.shell.shell")

from pathlib import Path

from PIL import Image

from cases.devs.taskbar import setup_taskbar_icon, weekly_top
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
    # ...nor the real weekly scheduled task (issue #53).
    tasks = []
    monkeypatch.setattr(weekly_top, "install_task", lambda: tasks.append("install"))
    monkeypatch.setattr(weekly_top, "remove_task", lambda: tasks.append("remove"))
    monkeypatch.setattr(weekly_top, "task_registered", lambda: False)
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
    tasks = []
    monkeypatch.setattr(weekly_top, "install_task", lambda: tasks.append("install"))
    monkeypatch.setattr(weekly_top, "remove_task", lambda: tasks.append("remove"))

    setup_taskbar_icon.main([])
    assert tasks == ["install"]

    text = wrapper_path("run_json_minify.bat").read_text(encoding="oem")
    assert f'"{command_path("json-pretty")}" -m' in text
    assert "title Boring - json-pretty -m" in text

    setup_taskbar_icon.uninstall()

    assert not wrapper_path("run_json_minify.bat").exists()
    assert tasks == ["install", "remove"]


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

    titles = [entry[0] for entry in entries if entry]
    assert "Decode base64 (b64d, Ctrl+Alt+D)" in titles
    assert "Encode base64 (b64e)" in titles


def test_the_qr_command_comes_right_after_encode_base64():
    titles = [title for title, _target, _tip in setup_taskbar_icon.TASKS]
    assert titles[titles.index("Encode base64 (b64e)") + 1] == "QR code from clipboard (qr)"
    assert ("QR code from clipboard (qr)", "run_qr.bat", "qr") in setup_taskbar_icon.TASKS
    assert any(w.file_name == "run_qr.bat" and w.command == "qr" for w in setup_taskbar_icon.WRAPPERS)
    assert "qr" in setup_taskbar_icon.needed_commands()


def test_reading_a_qr_code_comes_right_after_making_one():
    titles = [title for title, _target, _tip in setup_taskbar_icon.TASKS]
    assert titles[titles.index("QR code from clipboard (qr)") + 1] == "Read QR code from clipboard (qrd)"
    assert ("Read QR code from clipboard (qrd)", "run_qrd.bat", "qrd") in setup_taskbar_icon.TASKS
    assert any(w.file_name == "run_qrd.bat" and w.command == "qrd" for w in setup_taskbar_icon.WRAPPERS)
    assert "qrd" in setup_taskbar_icon.needed_commands()


# --- last week's top commands at the bottom (issue #53) ---

GUI = {"boring-admin", "text-actions", "translate"}


def test_the_top_commands_come_last_after_a_separator():
    entries = setup_taskbar_icon.jump_list_entries({}, ["makezip", "translate", "b64d"], GUI)

    assert entries[-4] is None
    assert entries[-3:] == [
        ("makezip", "top_makezip.bat", "makezip"),
        ("translate", "translate.exe", "translate"),
        ("Decode base64 (b64d)", "top_b64d.bat", "b64d"),
    ]


def test_a_top_command_is_not_also_in_its_fixed_place():
    entries = setup_taskbar_icon.jump_list_entries({}, ["b64d", "json-pretty", "boring-admin"], GUI)

    tips = [entry[2] for entry in entries if entry]
    assert tips.count("b64d") == tips.count("json-pretty") == tips.count("boring-admin") == 1
    assert "json-pretty -m" in tips  # the variant stays
    assert tips[-3:] == ["b64d", "json-pretty", "boring-admin"]


def test_no_top_commands_no_separator():
    entries = setup_taskbar_icon.jump_list_entries({}, [], GUI)

    assert None not in entries
    assert len(entries) == len(setup_taskbar_icon.TASKS)


def test_a_top_command_shows_its_hotkey():
    entries = setup_taskbar_icon.jump_list_entries({"makezip": "^!z"}, ["makezip"], GUI)

    assert entries[-1][0] == "makezip (Ctrl+Alt+Z)"


def test_the_top_console_commands_get_launchers_and_the_old_ones_go():
    setup_taskbar_icon.write_top_wrappers(["makezip", "translate"], GUI)
    assert wrapper_path("top_makezip.bat").is_file()
    assert not wrapper_path("top_translate.bat").exists()  # started from its .exe

    setup_taskbar_icon.write_top_wrappers(["stats"], GUI)
    assert wrapper_path("top_stats.bat").is_file()
    assert not wrapper_path("top_makezip.bat").exists()


def test_the_windowed_apps_are_known():
    assert {"boring-admin", "text-actions", "translate"} <= setup_taskbar_icon.windowed_commands()


def test_register_jump_list_with_top_commands_and_a_separator():
    # Smoke test of the real COM calls, under the test app id.
    setup_taskbar_icon.generate_icon()
    setup_taskbar_icon.create_main_shortcut()

    setup_taskbar_icon.register_jump_list(["makezip", "translate", "b64d"])

    assert wrapper_path("top_makezip.bat").is_file()


def test_register_jump_list_keeps_the_saved_top(monkeypatch):
    weekly_top.save_top(weekly_top.last_week(weekly_top.date.today())[0], ["stats"])
    entries = []
    monkeypatch.setattr(setup_taskbar_icon, "make_task_collection", lambda given: entries.extend(given))
    monkeypatch.setattr(setup_taskbar_icon.pythoncom, "CoCreateInstance", lambda *a: FakeList())

    setup_taskbar_icon.register_jump_list()

    assert entries[-1] == ("stats", "top_stats.bat", "stats")


def test_uninstall_removes_the_top_launchers_and_the_saved_top():
    weekly_top.save_top(weekly_top.date.today(), ["stats"])
    setup_taskbar_icon.write_top_wrappers(["stats"], GUI)

    setup_taskbar_icon.uninstall()

    assert not wrapper_path("top_stats.bat").exists()
    assert weekly_top.saved_top() == []


class FakeList:
    def __getattr__(self, name):
        return lambda *args: None
