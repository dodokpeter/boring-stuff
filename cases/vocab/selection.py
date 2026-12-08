# The highlighted text of whatever window is in front (issue #125). Windows
# doesn't tell a program what is highlighted, so it is copied: wait until the
# hotkey's keys are let go, press Ctrl+C, wait for the clipboard to change,
# read it - then put back the text that was in the clipboard before.
#
# Only text is put back: if the clipboard held a picture or files, Ctrl+C
# has replaced them and they're gone (the copied text stays instead).

import sys
import time

VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN = 0x11, 0x10, 0x12, 0x5B, 0x5C
VK_C = 0x43
KEYEVENTF_KEYUP = 0x0002
RELEASE_WAIT = 1.5  # seconds to wait for the hotkey's keys to be let go
COPY_WAIT = 0.8  # seconds to wait for the window to copy


class Clipboard:
    """The Windows clipboard, through pywin32 - replaced by a fake in tests."""

    def sequence(self):
        import win32clipboard

        return win32clipboard.GetClipboardSequenceNumber()

    def text(self):
        """The clipboard's text, or None if it holds no text."""
        import win32clipboard
        import win32con

        for _attempt in range(10):  # another program may hold it open for a moment
            try:
                win32clipboard.OpenClipboard()
                break
            except Exception:  # noqa: BLE001 - pywintypes.error
                time.sleep(0.05)
        else:
            return None
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return None
        finally:
            win32clipboard.CloseClipboard()

    def set_text(self, text):
        import pyperclip

        pyperclip.copy(text)

    def keys_down(self):
        import win32api

        return any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN))

    def press_copy(self):
        import win32api

        win32api.keybd_event(VK_CONTROL, 0, 0, 0)
        win32api.keybd_event(VK_C, 0, 0, 0)
        win32api.keybd_event(VK_C, 0, KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def wait(condition, seconds, step=0.02, sleep=time.sleep):
    """Wait up to `seconds` for condition() - True if it came true."""
    for _ in range(max(1, int(seconds / step))):
        if condition():
            return True
        sleep(step)
    return condition()


def highlighted_text(clipboard=None, sleep=time.sleep):
    """(text, copied): the highlighted text and True, or - when nothing got
    copied (nothing highlighted, a window that doesn't copy) - the
    clipboard's own text and False."""
    if clipboard is None:
        if sys.platform != "win32":  # no Ctrl+C to press: the clipboard is all there is
            import pyperclip

            return pyperclip.paste() or "", False
        clipboard = Clipboard()
    wait(lambda: not clipboard.keys_down(), RELEASE_WAIT, sleep=sleep)
    before_text = clipboard.text()
    before = clipboard.sequence()
    clipboard.press_copy()
    if not wait(lambda: clipboard.sequence() != before, COPY_WAIT, sleep=sleep):
        return before_text or "", False
    sleep(0.05)  # some programs write the clipboard in more than one step
    copied = clipboard.text() or ""
    if before_text is not None and before_text != copied:
        clipboard.set_text(before_text)
    return copied, True
