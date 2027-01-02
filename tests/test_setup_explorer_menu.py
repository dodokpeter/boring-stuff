import pytest

pytest.importorskip("winreg")

import winreg

from cases.devs.explorer_menu import setup_explorer_menu
from core.wrappers import command_path, render, wrapper_path


@pytest.fixture(autouse=True)
def isolated_submenu_name(monkeypatch, tmp_path):
    # Never touch the real "Boring" submenu - that's the one that would
    # show up in the developer's actual right-click menu. Also stub out
    # generate_icon() so register_all() doesn't regenerate the real
    # ~/.boring-stuff/boring.ico on every test run.
    monkeypatch.setattr(setup_explorer_menu, "SUBMENU_NAME", "BoringTest")
    monkeypatch.setattr(setup_explorer_menu, "generate_icon", lambda icon_path: None)
    # Nor the real "Send to" folder.
    monkeypatch.setattr(setup_explorer_menu, "SENDTO_DIR", tmp_path / "SendTo")
    yield
    setup_explorer_menu.uninstall()


def read_default_value(path):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        value, _type = winreg.QueryValueEx(key, None)
        return value


def read_named_value(path, name):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        value, _type = winreg.QueryValueEx(key, name)
        return value


def key_exists_value(path, name):
    try:
        read_named_value(path, name)
        return True
    except FileNotFoundError:
        return False


def key_exists(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path):
            return True
    except FileNotFoundError:
        return False


def test_register_boring_submenu_creates_muiverb_and_subcommands(tmp_path):
    setup_explorer_menu.register_boring_submenu("BoringTestClass", [("Item", "Do the thing", "run_x.bat")])

    base = "Software\\Classes\\BoringTestClass\\shell\\BoringTest"
    assert read_named_value(base, "MUIVerb") == setup_explorer_menu.SUBMENU_LABEL
    assert read_named_value(base, "SubCommands") == ""

    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestClass")


def test_register_boring_submenu_sets_icon(tmp_path):
    setup_explorer_menu.register_boring_submenu("BoringTestClassIcon", [("Item", "Do the thing", "run_x.bat")])

    base = "Software\\Classes\\BoringTestClassIcon\\shell\\BoringTest"
    assert read_named_value(base, "Icon") == str(setup_explorer_menu.ICON_PATH)

    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestClassIcon")


def test_register_all_generates_the_icon(monkeypatch):
    calls = []
    monkeypatch.setattr(setup_explorer_menu, "generate_icon", lambda icon_path: calls.append(icon_path))

    setup_explorer_menu.register_all()

    assert calls == [setup_explorer_menu.ICON_PATH]


def test_register_boring_submenu_creates_item_and_command(tmp_path):
    setup_explorer_menu.register_boring_submenu("BoringTestClass2", [("Item", "Do the thing", "run_x.bat")])

    item_base = "Software\\Classes\\BoringTestClass2\\shell\\BoringTest\\shell\\Item"
    assert read_named_value(item_base, "MUIVerb") == "Do the thing"

    command = read_default_value(f"{item_base}\\command")
    expected_bat = wrapper_path("run_x.bat")
    assert command == f'"{expected_bat}" "%1"'

    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestClass2")


def test_register_boring_submenu_creates_multiple_items(tmp_path):
    setup_explorer_menu.register_boring_submenu(
        "BoringTestClass3",
        [("First", "First item", "run_a.bat"), ("Second", "Second item", "run_b.bat")],
    )

    first_item = "Software\\Classes\\BoringTestClass3\\shell\\BoringTest\\shell\\First"
    second_item = "Software\\Classes\\BoringTestClass3\\shell\\BoringTest\\shell\\Second"
    assert read_named_value(first_item, "MUIVerb") == "First item"
    assert read_named_value(second_item, "MUIVerb") == "Second item"

    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestClass3")


def test_register_all_covers_star_directory_and_every_extension():
    setup_explorer_menu.register_all()

    assert key_exists("Software\\Classes\\*\\shell\\BoringTest")
    assert key_exists("Software\\Classes\\Directory\\shell\\BoringTest")
    for extension in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION:
        key = setup_explorer_menu.system_file_association_key(extension)
        assert key_exists(f"Software\\Classes\\{key}\\shell\\BoringTestByType")


def test_register_all_puts_both_move_items_on_files_and_folders():
    setup_explorer_menu.register_all()

    for class_key in ("*", "Directory"):
        assert key_exists(f"Software\\Classes\\{class_key}\\shell\\BoringTest\\shell\\MoveToShare")
        assert key_exists(f"Software\\Classes\\{class_key}\\shell\\BoringTest\\shell\\MoveToOutput")


def test_register_all_puts_makezip_on_folders_but_not_on_files():
    setup_explorer_menu.register_all()

    directory_item = "Software\\Classes\\Directory\\shell\\BoringTest\\shell\\MakeZip"
    assert key_exists(directory_item)
    assert read_named_value(directory_item, "MUIVerb") == "Make a zip version"
    command = read_default_value(f"{directory_item}\\command")
    assert command == f'"{wrapper_path("run_makezip.bat")}" "%1"'

    assert not key_exists("Software\\Classes\\*\\shell\\BoringTest\\shell\\MakeZip")

    setup_explorer_menu.uninstall()

    assert not key_exists(directory_item)


def test_register_all_puts_both_mp4to3_and_splitfiles_on_mp4():
    setup_explorer_menu.register_all()

    base = "Software\\Classes\\SystemFileAssociations\\.mp4\\shell\\BoringTestByType\\shell"
    assert key_exists(f"{base}\\Mp4to3")
    assert key_exists(f"{base}\\Splitfiles")

    setup_explorer_menu.uninstall()

    assert not key_exists(f"{base}\\Mp4to3")
    assert not key_exists(f"{base}\\Splitfiles")


def test_register_all_puts_rename_with_date_on_files_and_folders():
    setup_explorer_menu.register_all()

    for class_key in ("*", "Directory"):
        item = f"Software\\Classes\\{class_key}\\shell\\BoringTest\\shell\\DateRename"
        assert read_named_value(item, "MUIVerb") == "Rename with date"
        command = read_default_value(f"{item}\\command")
        assert command == f'"{wrapper_path("run_daterename.bat")}" "%1"'


def test_register_all_puts_the_exif_rename_on_folders_and_exif_images_only():
    setup_explorer_menu.register_all()

    assert key_exists("Software\\Classes\\Directory\\shell\\BoringTest\\shell\\DateRenameExif")
    assert not key_exists("Software\\Classes\\*\\shell\\BoringTest\\shell\\DateRenameExif")
    for extension in setup_explorer_menu.EXIF_EXTENSIONS:
        key = setup_explorer_menu.system_file_association_key(extension)
        assert key_exists(f"Software\\Classes\\{key}\\shell\\BoringTestByType\\shell\\DateRenameExif")
    for extension in (".png", ".mp4", ".msg"):
        key = setup_explorer_menu.system_file_association_key(extension)
        assert not key_exists(f"Software\\Classes\\{key}\\shell\\BoringTestByType\\shell\\DateRenameExif")


def test_jpg_keeps_negative_alongside_shrink_and_the_exif_rename():
    names = [name for name, _label, _bat in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION[".jpg"]]
    assert names == ["Negative", "Shrink", "DateRenameExif"]


def test_shrink_is_offered_on_pictures_and_videos_only():
    offered = {
        extension
        for extension, items in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION.items()
        if any(name == "Shrink" for name, _label, _bat in items)
    }
    assert offered == {".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov"}


def test_epubconvert_is_offered_on_epub_only_next_to_summarize():
    offered = {
        extension
        for extension, items in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION.items()
        if any(name == "EpubConvert" for name, _label, _bat in items)
    }
    assert offered == {".epub"}
    names = [name for name, _label, _bat in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION[".epub"]]
    assert names == ["Summarizator", "EpubConvert"]


def test_every_menu_item_has_a_launcher():
    items = setup_explorer_menu.FILE_ITEMS + setup_explorer_menu.DIRECTORY_ITEMS
    for extension_items in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION.values():
        items += extension_items
    launchers = {wrapper.file_name for wrapper in setup_explorer_menu.WRAPPERS}
    for _name, _label, bat in items:
        assert bat in launchers, bat
    assert setup_explorer_menu.SENDTO_BAT in launchers


def test_register_all_writes_launchers_that_run_the_installed_commands():
    setup_explorer_menu.register_all()

    for wrapper in setup_explorer_menu.WRAPPERS:
        text = wrapper_path(wrapper.file_name).read_text(encoding="oem")
        assert f'"{command_path(wrapper.command)}"' in text, wrapper.file_name
    assert 'move-to.exe" -s "%~1"' in wrapper_path("run_move_to_share.bat").read_text(encoding="oem")


def test_uninstall_removes_the_launchers():
    setup_explorer_menu.register_all()

    setup_explorer_menu.uninstall()

    assert not wrapper_path("run_makezip.bat").parent.exists()


def test_setup_stops_when_a_command_is_not_installed(monkeypatch, capsys):
    monkeypatch.setattr(setup_explorer_menu, "missing_commands", lambda names: ["makezip"])
    registered = []
    monkeypatch.setattr(setup_explorer_menu, "register_all", lambda: registered.append(True))

    with pytest.raises(SystemExit) as stopped:
        setup_explorer_menu.main([])

    assert stopped.value.code == 1
    assert registered == []
    assert "Not installed: makezip" in capsys.readouterr().out


def test_per_extension_submenu_never_shares_the_star_key_name():
    # Explorer merges same-named verbs from "*" and SystemFileAssociations
    # into one entry (label from one, items from the other), which hid
    # "Invert to negative" on .jpg - confirmed for real.
    setup_explorer_menu.register_all()

    for extension in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION:
        key = setup_explorer_menu.system_file_association_key(extension)
        assert not key_exists(f"Software\\Classes\\{key}\\shell\\BoringTest")


def test_star_submenu_is_hidden_on_extensions_with_their_own_submenu():
    setup_explorer_menu.register_all()

    applies_to = read_named_value("Software\\Classes\\*\\shell\\BoringTest", "AppliesTo")
    assert applies_to.startswith("NOT (")
    for extension in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION:
        assert f"System.FileExtension:={extension}" in applies_to
    assert not key_exists_value("Software\\Classes\\Directory\\shell\\BoringTest", "AppliesTo")


def test_per_extension_submenu_also_carries_the_general_file_items():
    setup_explorer_menu.register_all()

    base = "Software\\Classes\\SystemFileAssociations\\.jpg\\shell\\BoringTestByType"
    assert read_named_value(base, "MUIVerb") == setup_explorer_menu.SUBMENU_LABEL
    for name in ("MoveToShare", "MoveToOutput", "DateRename", "Negative", "DateRenameExif"):
        assert key_exists(f"{base}\\shell\\{name}")


def test_register_all_removes_the_old_colliding_per_extension_key():
    setup_explorer_menu.register_boring_submenu(
        "SystemFileAssociations\\.jpg", [("Negative", "Invert to negative", "run_negative.bat")]
    )

    setup_explorer_menu.register_all()

    assert not key_exists("Software\\Classes\\SystemFileAssociations\\.jpg\\shell\\BoringTest")


def test_applies_to_all_except():
    assert (
        setup_explorer_menu.applies_to_all_except([".jpg", ".mp4"])
        == "NOT (System.FileExtension:=.jpg OR System.FileExtension:=.mp4)"
    )


def test_register_all_registers_under_system_file_associations_not_the_bare_extension():
    # A verb registered directly under "<ext>\shell" is never actually
    # merged into Explorer's context menu once the extension has its own
    # ProgID (confirmed for real - see issue #67) - so register_all()
    # must not use that location at all.
    setup_explorer_menu.register_all()

    assert not key_exists("Software\\Classes\\.mp4\\shell\\BoringTest")


def test_uninstall_removes_everything_register_all_created():
    setup_explorer_menu.register_all()

    setup_explorer_menu.uninstall()

    assert not key_exists("Software\\Classes\\*\\shell\\BoringTest")
    assert not key_exists("Software\\Classes\\Directory\\shell\\BoringTest")
    for extension in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION:
        key = setup_explorer_menu.system_file_association_key(extension)
        assert not key_exists(f"Software\\Classes\\{key}\\shell\\BoringTest")
        assert not key_exists(f"Software\\Classes\\{key}\\shell\\BoringTestByType")


def test_uninstall_also_removes_a_menu_registered_at_the_old_location():
    # Cleans up for anyone who ran the pre-#67-fix version of this script,
    # which registered directly under "<ext>\shell" (see above).
    setup_explorer_menu.register_boring_submenu(".mp4", [("Mp4to3", "Extract mp3 (mp4to3)", "run_mp4to3.bat")])

    setup_explorer_menu.uninstall()

    assert not key_exists("Software\\Classes\\.mp4\\shell\\BoringTest")


def test_uninstall_runs_without_error_when_nothing_was_installed():
    setup_explorer_menu.uninstall()  # must not raise


def test_delete_key_tree_removes_nested_keys():
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestTree\\a\\b\\c").Close()

    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, "Software\\Classes\\BoringTestTree")

    assert not key_exists("Software\\Classes\\BoringTestTree")


def test_delete_key_tree_is_a_noop_for_a_missing_key():
    path = "Software\\Classes\\BoringTestDoesNotExist"
    setup_explorer_menu.delete_key_tree(winreg.HKEY_CURRENT_USER, path)  # must not raise


def test_main_uninstall_flag_calls_uninstall(monkeypatch):
    called = []
    monkeypatch.setattr(setup_explorer_menu, "uninstall", lambda: called.append(True))

    setup_explorer_menu.main(["--uninstall"])

    assert called == [True]


def test_main_installs_by_default(monkeypatch):
    called = []
    monkeypatch.setattr(setup_explorer_menu, "register_all", lambda: called.append(True))

    setup_explorer_menu.main([])

    assert called == [True]


def test_register_all_puts_splitfiles_on_pdf():
    setup_explorer_menu.register_all()

    base = "Software\\Classes\\SystemFileAssociations\\.pdf\\shell\\BoringTestByType\\shell"
    assert key_exists(f"{base}\\Splitfiles")
    assert not key_exists(f"{base}\\Mp4to3")


def test_register_all_puts_joinfiles_on_folders_but_not_on_files():
    setup_explorer_menu.register_all()

    item = "Software\\Classes\\Directory\\shell\\BoringTest\\shell\\Joinfiles"
    assert read_named_value(item, "MUIVerb") == "Join files (joinfiles)"
    assert read_default_value(f"{item}\\command") == f'"{wrapper_path("run_joinfiles.bat")}" "%1"'
    assert not key_exists("Software\\Classes\\*\\shell\\BoringTest\\shell\\Joinfiles")


def test_summarize_item_matches_the_types_summarizator_can_read():
    from cases.devs import summarizator

    assert sorted(setup_explorer_menu.SUMMARIZE_EXTENSIONS) == sorted(summarizator.EXTRACTORS)


def test_register_all_puts_summarize_on_document_types_only():
    setup_explorer_menu.register_all()

    def summarize_item(extension):
        key = setup_explorer_menu.system_file_association_key(extension)
        return f"Software\\Classes\\{key}\\shell\\BoringTestByType\\shell\\Summarizator"

    for extension in setup_explorer_menu.SUMMARIZE_EXTENSIONS:
        assert read_named_value(summarize_item(extension), "MUIVerb") == "Summarize (summarizator)"
    for extension in (".jpg", ".mp4"):
        assert not key_exists(summarize_item(extension))
    assert not key_exists("Software\\Classes\\*\\shell\\BoringTest\\shell\\Summarizator")
    assert not key_exists("Software\\Classes\\Directory\\shell\\BoringTest\\shell\\Summarizator")


def test_msg_has_summarize_alongside_extract_email():
    names = [name for name, _label, _bat in setup_explorer_menu.FILE_ONLY_ITEMS_BY_EXTENSION[".msg"]]
    assert names == ["DateRenameSent", "EmailExtract", "Summarizator"]


def test_email_items_are_on_folders_and_msg_files_only():
    setup_explorer_menu.register_all()

    folder = "Software\\Classes\\Directory\\shell\\BoringTest\\shell"
    msg = "Software\\Classes\\SystemFileAssociations\\.msg\\shell\\BoringTestByType\\shell"
    for name in ("DateRenameSent", "EmailExtract"):
        assert key_exists(f"{folder}\\{name}")
        assert key_exists(f"{msg}\\{name}")
        assert not key_exists(f"Software\\Classes\\*\\shell\\BoringTest\\shell\\{name}")
    assert 'daterename.exe" --sent "%~1"' in wrapper_path("run_daterename_sent.bat").read_text(encoding="utf-8")


def test_the_submenu_stays_with_more_than_15_selected_files():
    # Explorer drops a verb without this above 15 files - confirmed for real.
    setup_explorer_menu.register_all()

    assert read_named_value("Software\\Classes\\Directory\\shell\\BoringTest", "MultiSelectModel") == "Player"
    for extension in (".msg", ".jpg"):
        key = setup_explorer_menu.system_file_association_key(extension)
        assert read_named_value(f"Software\\Classes\\{key}\\shell\\BoringTestByType", "MultiSelectModel") == "Player"


def test_uninstall_removes_the_summarize_item():
    setup_explorer_menu.register_all()

    setup_explorer_menu.uninstall()

    key = setup_explorer_menu.system_file_association_key(".txt")
    assert not key_exists(f"Software\\Classes\\{key}\\shell\\BoringTestByType")


# --- "Send to" shortcut (issue #85) ---------------------------------------------


def test_register_all_creates_the_send_to_shortcut_with_icon_and_target():
    import pythoncom
    from win32com.shell import shell

    setup_explorer_menu.register_all()

    path = setup_explorer_menu.sendto_shortcut_path()
    assert path.name == "Boring - Summarize.lnk"
    assert path.is_file()
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLinkW
    )
    link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
    target, _data = link.GetPath(0)
    assert target.lower() == str(wrapper_path("run_summarizator_many.bat")).lower()
    icon, _index = link.GetIconLocation()
    assert icon.lower() == str(setup_explorer_menu.ICON_PATH).lower()


def test_uninstall_removes_the_send_to_shortcut():
    setup_explorer_menu.register_all()

    setup_explorer_menu.uninstall()

    assert not setup_explorer_menu.sendto_shortcut_path().exists()


def launcher(file_name):
    return render(next(w for w in setup_explorer_menu.WRAPPERS if w.file_name == file_name))


def test_send_to_bat_passes_every_argument_to_summarizator():
    text = launcher("run_summarizator_many.bat")

    assert 'summarizator.exe" %*' in text


def test_menu_bat_collects_and_closes_at_once_when_handed_over():
    from cases.devs import summarizator

    text = launcher("run_summarizator.bat")

    assert '--collect "%~1"' in text
    assert f"if %errorlevel%=={summarizator.HANDED_OVER_EXIT_CODE} exit /b 0" in text


# --- hotkeys in the labels (issue #112) ---


def test_an_item_shows_its_commands_hotkey():
    hotkeys = {"makezip": "^!z", "move-to": "^!m", "daterename": "^!r"}

    assert setup_explorer_menu.item_label("Make a zip version", "run_makezip.bat", hotkeys) == (
        "Make a zip version (Ctrl+Alt+Z)"
    )
    assert setup_explorer_menu.item_label("Rename with date", "run_daterename.bat", hotkeys) == (
        "Rename with date (Ctrl+Alt+R)"
    )
    # A variant with an option of its own doesn't run what the hotkey runs.
    assert setup_explorer_menu.item_label("Move to share", "run_move_to_share.bat", hotkeys) == "Move to share"
    assert setup_explorer_menu.item_label("Rename with photo date (EXIF)", "run_daterename_exif.bat", hotkeys) == (
        "Rename with photo date (EXIF)"
    )
    assert setup_explorer_menu.item_label("Summarize (summarizator)", "run_summarizator.bat", {}) == (
        "Summarize (summarizator)"
    )


def test_register_all_writes_the_hotkeys_once_they_are_set_up(tmp_path):
    folder = tmp_path / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text('hotkeys:\n  makezip: "^!z"\n', encoding="utf-8")
    (folder / "boring-stuff.ahk").write_text("; script", encoding="utf-8")

    setup_explorer_menu.register_all()

    item = "Software\\Classes\\Directory\\shell\\BoringTest\\shell\\MakeZip"
    assert read_named_value(item, "MUIVerb") == "Make a zip version (Ctrl+Alt+Z)"


def test_is_registered():
    assert not setup_explorer_menu.is_registered()

    setup_explorer_menu.register_all()

    assert setup_explorer_menu.is_registered()
