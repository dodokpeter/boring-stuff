# Only one Boring admin window at a time (issue #99): a named Windows mutex
# says whether one is already open, and a second start brings that window
# to the front instead of opening another. On other systems every start
# opens a window.

import sys

ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "Local\\BoringStuff.BoringAdmin"
WINDOW_TITLE_PREFIX = "Boring admin - "
TK_WINDOW_CLASS = "TkTopLevel"

_held = []  # the mutex handle lives as long as the process


def already_running(name=MUTEX_NAME):
    """True if another process (or an earlier call here) holds the mutex
    `name`; otherwise this process takes it and False is returned."""
    if sys.platform != "win32":
        return False
    import win32api
    import win32event

    handle = win32event.CreateMutex(None, False, name)
    if win32api.GetLastError() == ERROR_ALREADY_EXISTS:
        handle.Close()
        return True
    _held.append(handle)
    return False


def find_window(prefix=WINDOW_TITLE_PREFIX):
    """The handle of a visible top-level window whose title starts with
    `prefix`, or None."""
    import win32gui

    found = []

    def check(hwnd, _extra):
        if (
            win32gui.IsWindowVisible(hwnd)
            and win32gui.GetClassName(hwnd) == TK_WINDOW_CLASS  # not e.g. a browser tab with that title
            and win32gui.GetWindowText(hwnd).startswith(prefix)
        ):
            found.append(hwnd)
        return True

    win32gui.EnumWindows(check, None)
    return found[0] if found else None


def focus_window(prefix=WINDOW_TITLE_PREFIX):
    """Restore and bring to the front the window found by find_window();
    False if there is none."""
    import win32con
    import win32gui

    hwnd = find_window(prefix)
    if hwnd is None:
        return False
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except win32gui.error:
        pass  # Windows refused the focus - the window is still restored
    return True


def set_app_id(app_id):
    """Group this process's windows under the pinned Boring taskbar icon,
    which has the same AppUserModelID (see setup_taskbar_icon.py)."""
    if sys.platform != "win32":
        return
    import win32com.shell.shell as shell

    shell.SetCurrentProcessExplicitAppUserModelID(app_id)
