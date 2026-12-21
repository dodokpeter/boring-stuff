# qr - a QR code of the clipboard text, put back as an image (issue #178).

import io
import sys

import pytest
from PIL import Image

from cases.devs import qr_clip
from core.text_actions import TextActionError


def modules(image):
    """The QR's size in modules, and its quiet zone in modules: read from
    the image (10 px a module, black on white)."""
    width, height = image.size
    assert width == height and width % qr_clip.SCALE == 0
    pixels = image.convert("L").load()
    row = height // 2
    border = next(x for x in range(width) if pixels[x, row] == 0 or pixels[x, 4 * qr_clip.SCALE + 5] == 0)
    return width // qr_clip.SCALE, border // qr_clip.SCALE


def test_a_url_gives_a_black_on_white_qr_with_the_quiet_zone():
    image = qr_clip.make_qr("https://example.com/path?q=1")

    assert image.mode == "RGB"
    assert {color for _count, color in image.getcolors()} == {(0, 0, 0), (255, 255, 255)}
    size, quiet = modules(image)
    assert quiet == qr_clip.QUIET_ZONE
    version = (size - 2 * qr_clip.QUIET_ZONE - 17) // 4
    assert 1 <= version <= 4  # a short URL is a small code
    pixels = image.load()
    # the top-left finder pattern starts right after the quiet zone
    corner = qr_clip.QUIET_ZONE * qr_clip.SCALE
    assert pixels[corner, corner] == (0, 0, 0) and pixels[corner - 1, corner - 1] == (255, 255, 255)


def test_the_code_holds_the_text_in_utf8_at_level_m(monkeypatch):
    made = []
    real = qr_clip.segno.make
    monkeypatch.setattr(qr_clip.segno, "make", lambda *a, **k: made.append((a, k)) or real(*a, **k))

    qr_clip.make_qr("Ľubomír, čaj")

    (text,), options = made[0]
    assert text == "Ľubomír, čaj"
    assert options["error"] == "m" and options["encoding"] == "utf-8" and options["micro"] is False


def test_the_largest_text_that_fits_and_one_byte_more():
    largest = qr_clip.make_qr("a" * (qr_clip.MAX_BYTES - 2) + "é")  # 2,331 bytes
    assert largest.size[0] == (177 + 2 * qr_clip.QUIET_ZONE) * qr_clip.SCALE  # version 40

    with pytest.raises(TextActionError) as error:
        qr_clip.make_qr("a" * (qr_clip.MAX_BYTES - 1) + "é")
    message = str(error.value)
    assert "2,331 characters (2,332 bytes)" in message and "at most about 2,331 bytes" in message


def test_no_text_is_an_error():
    with pytest.raises(TextActionError):
        qr_clip.make_qr("")


def test_dib_bytes_are_a_bmp_without_its_file_header():
    image = qr_clip.make_qr("x")
    data = qr_clip.dib_bytes(image)

    assert int.from_bytes(data[:4], "little") == 40  # BITMAPINFOHEADER
    assert int.from_bytes(data[4:8], "little", signed=True) == image.width
    restored = Image.open(
        io.BytesIO(b"BM" + (len(data) + 14).to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little") + data)
    )
    assert restored.size == image.size


class FakeClipboard:
    CF_DIB = 8

    def __init__(self, busy=0):
        self.busy = busy
        self.calls = []

    def OpenClipboard(self):
        if self.busy:
            self.busy -= 1
            raise self.error(5, "OpenClipboard", "Access is denied.")
        self.calls.append("open")

    def EmptyClipboard(self):
        self.calls.append("empty")

    def SetClipboardData(self, kind, data):
        self.calls.append(("set", kind, len(data)))

    def CloseClipboard(self):
        self.calls.append("close")


@pytest.fixture
def clipboard(monkeypatch):
    pywintypes = pytest.importorskip("pywintypes")
    fake = FakeClipboard()
    fake.error = pywintypes.error
    monkeypatch.setitem(sys.modules, "win32clipboard", fake)
    return fake


def test_the_image_goes_to_the_clipboard_as_a_dib(clipboard):
    image = qr_clip.make_qr("hello")

    qr_clip.copy_image(image)

    assert clipboard.calls == ["open", "empty", ("set", 8, len(qr_clip.dib_bytes(image))), "close"]


def test_a_busy_clipboard_is_tried_again(clipboard):
    clipboard.busy = 2
    waits = []

    qr_clip.copy_image(qr_clip.make_qr("hello"), sleep=waits.append)

    assert len(waits) == 2 and clipboard.calls[0] == "open" and clipboard.calls[-1] == "close"


def test_a_clipboard_that_stays_busy_is_an_os_error(clipboard):
    clipboard.busy = 100

    with pytest.raises(OSError, match="in use by another program"):
        qr_clip.copy_image(qr_clip.make_qr("hello"), attempts=3, sleep=lambda s: None)
    assert clipboard.calls == []


def test_the_clipboard_is_closed_when_writing_fails(clipboard):
    def broken(kind, data):
        raise clipboard.error(0, "SetClipboardData", "failed")

    clipboard.SetClipboardData = broken

    with pytest.raises(OSError, match="Could not put the QR code in the clipboard: failed"):
        qr_clip.copy_image(qr_clip.make_qr("hello"))
    assert clipboard.calls == ["open", "empty", "close"]


@pytest.fixture
def command(monkeypatch):
    copied, recorded = [], []
    monkeypatch.setattr(qr_clip, "copy_image", copied.append)
    monkeypatch.setattr(qr_clip, "record_usage", recorded.append)
    monkeypatch.setattr(qr_clip, "ensure_allowed", lambda name: recorded.append(f"allowed {name}"))
    return copied, recorded


def test_qr_puts_the_image_in_the_clipboard_and_says_so(monkeypatch, command, capsys):
    copied, recorded = command
    monkeypatch.setattr(qr_clip.pyperclip, "paste", lambda: "https://example.com")

    qr_clip.main()

    assert len(copied) == 1 and copied[0].mode == "RGB"
    assert recorded == ["allowed qr", "qr"]
    assert capsys.readouterr().out == "QR code of 19 characters copied to clipboard.\n"


@pytest.mark.parametrize("text", ["", None])
def test_qr_without_text_exits_1(monkeypatch, command, capsys, text):
    copied, _recorded = command
    monkeypatch.setattr(qr_clip.pyperclip, "paste", lambda: text)

    with pytest.raises(SystemExit) as exit_info:
        qr_clip.main()

    assert exit_info.value.code == 1 and copied == []
    assert capsys.readouterr().out == "Clipboard is empty or contains no text.\n"


def test_qr_of_a_text_too_long_copies_nothing_and_exits_1(monkeypatch, command, capsys):
    copied, _recorded = command
    monkeypatch.setattr(qr_clip.pyperclip, "paste", lambda: "x" * 9000)

    with pytest.raises(SystemExit) as exit_info:
        qr_clip.main()

    assert exit_info.value.code == 1 and copied == []
    assert "too long for a QR code" in capsys.readouterr().out


def test_qr_with_a_failed_clipboard_write_says_so_and_exits_1(monkeypatch, clipboard, capsys):
    monkeypatch.setattr(qr_clip, "record_usage", lambda name: None)
    monkeypatch.setattr(qr_clip, "ensure_allowed", lambda name: None)
    monkeypatch.setattr(qr_clip.pyperclip, "paste", lambda: "hello")

    def out_of_memory(kind, data):
        raise clipboard.error(8, "SetClipboardData", "Not enough memory resources are available.")

    clipboard.SetClipboardData = out_of_memory

    with pytest.raises(SystemExit) as exit_info:
        qr_clip.main()

    assert exit_info.value.code == 1 and clipboard.calls[-1] == "close"
    assert "Could not put the QR code in the clipboard: Not enough memory" in capsys.readouterr().out


def test_qr_with_a_busy_clipboard_exits_1(monkeypatch, command, capsys):
    monkeypatch.setattr(qr_clip.pyperclip, "paste", lambda: "hello")

    def busy(image):
        raise OSError("The clipboard is in use by another program: Access is denied.")

    monkeypatch.setattr(qr_clip, "copy_image", busy)

    with pytest.raises(SystemExit) as exit_info:
        qr_clip.main()

    assert exit_info.value.code == 1
    assert "in use by another program" in capsys.readouterr().out
