# qrd - read the QR code in a clipboard image and copy its text (issue #179).
# The codes are made with qr's own generator (issue #178).

import io

import pytest
import segno
from PIL import Image

from cases.devs import qr_read
from cases.devs.qr_clip import make_qr


def sheet(*placed, size=(1400, 1000)):
    """A white image with QR codes of (text, (x, y)) pasted on it."""
    image = Image.new("RGB", size, "white")
    for text, at in placed:
        image.paste(make_qr(text), at)
    return image


def binary_qr(data):
    buffer = io.BytesIO()
    segno.make(data, mode="byte", error="m", micro=False).save(buffer, kind="png", scale=10, border=4)
    buffer.seek(0)
    return Image.open(buffer).convert("RGB")


@pytest.mark.parametrize(
    "text",
    ["https://example.com/path?q=1&x=2", "Ľubomír, čaj a káva - Žilina", "WIFI:T:WPA;S:home;P:secret;;", "a" * 1500],
)
def test_a_qr_made_by_qr_reads_back_as_the_same_text(text):
    assert qr_read.decode_image(make_qr(text)) == [text]


def test_several_codes_are_read_top_to_bottom_and_left_to_right():
    image = sheet(("third", (0, 520)), ("second", (700, 20)), ("first", (0, 0)), ("fourth", (700, 560)))

    assert qr_read.decode_image(image) == ["first", "second", "third", "fourth"]


def test_a_code_a_little_lower_in_the_same_row_still_comes_after_the_one_on_its_left():
    image = sheet(("right", (700, 0)), ("left", (0, 60)))

    assert qr_read.decode_image(image) == ["left", "right"]


def test_a_screenshot_style_image_with_alpha_is_read():
    image = sheet(("from a screenshot", (100, 100))).convert("RGBA")

    assert qr_read.decode_image(image) == ["from a screenshot"]


def test_an_image_without_a_code_says_so():
    with pytest.raises(qr_read.QrReadError, match="No QR code found in the image. Crop closer"):
        qr_read.decode_image(Image.new("RGB", (400, 300), "white"))


def test_binary_data_that_is_not_text_is_refused():
    with pytest.raises(qr_read.QrReadError, match="The QR code holds binary data, not text"):
        qr_read.decode_image(binary_qr(b"\xff\xfe\x00\x01binary"))


def test_binary_mode_data_that_is_utf8_text_is_read():
    assert qr_read.decode_image(binary_qr("čaj".encode())) == ["čaj"]


def test_with_several_codes_the_binary_one_is_named():
    image = sheet(("first", (0, 0)))
    image.paste(binary_qr(b"\xff\xfe\x00"), (700, 0))

    with pytest.raises(qr_read.QrReadError, match="QR code 2 holds binary data"):
        qr_read.decode_image(image)


# --- the clipboard ---------------------------------------------------------------------------


def test_the_clipboard_image_is_used():
    image = make_qr("x")
    assert qr_read.clipboard_image(lambda: image) is image


@pytest.mark.parametrize("content", [None, "just text", []])
def test_a_clipboard_without_an_image_gives_none(content):
    assert qr_read.clipboard_image(lambda: content) is None


def test_the_first_copied_file_that_is_an_image_is_used(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("not an image", encoding="utf-8")
    photo = tmp_path / "code.png"
    make_qr("from a file").save(photo)

    image = qr_read.clipboard_image(lambda: [str(tmp_path / "gone.png"), str(notes), str(photo)])

    assert qr_read.decode_image(image) == ["from a file"]


@pytest.fixture
def command(monkeypatch):
    copied, recorded = [], []
    monkeypatch.setattr(qr_read.pyperclip, "copy", copied.append)
    monkeypatch.setattr(qr_read, "record_usage", recorded.append)
    monkeypatch.setattr(qr_read, "ensure_allowed", lambda name: recorded.append(f"allowed {name}"))

    def clipboard(content):
        monkeypatch.setattr(qr_read.ImageGrab, "grabclipboard", lambda: content)

    return copied, recorded, clipboard


def test_qrd_copies_the_text_and_prints_it(command, capsys):
    copied, recorded, clipboard = command
    clipboard(make_qr("https://example.com"))

    qr_read.main()

    assert copied == ["https://example.com"]
    assert recorded == ["allowed qrd", "qrd"]
    assert capsys.readouterr().out == "QR code decoded and copied to clipboard:\nhttps://example.com\n"


def test_qrd_with_several_codes_copies_one_per_line_and_numbers_them(command, capsys):
    copied, _recorded, clipboard = command
    clipboard(sheet(("first", (0, 0)), ("second", (700, 0))))

    qr_read.main()

    assert copied == ["first\nsecond"]
    assert capsys.readouterr().out == (
        "2 QR codes decoded and copied to clipboard, one per line:\n1. first\n2. second\n"
    )


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("https://evil.example\rhttps://good.example", r"https://evil.example\rhttps://good.example"),
        ("evil\b\b\b\bgood", r"evil\x08\x08\x08\x08good"),
        ("evil\x1b[2Kgood", r"evil\x1b[2Kgood"),
        ("a\tb\x7fc\x85d", r"a\tb\x7fc\x85d"),
        ("evil\r\r\ngood", "evil\\r\ngood"),
        *((f"a{char}b", f"a\\u{ord(char):04x}b") for char in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"),
    ],
)
def test_control_characters_are_shown_escaped(text, shown):
    assert qr_read.printable(text) == (shown, True)


@pytest.mark.parametrize("text", ["https://example.com", "Ľubomír, čaj 🍵", "שלום", r"C:\new\readme", "one\ntwo\n"])
def test_ordinary_text_is_shown_unchanged(text):
    assert qr_read.printable(text) == (text, False)


def test_qrd_prints_a_carriage_return_escaped_but_copies_it_exactly(command, capsys):
    copied, _recorded, clipboard = command
    text = "https://evil.example/login\rhttps://good.example.com      "
    clipboard(make_qr(text))

    qr_read.main()

    assert copied == [text]
    assert capsys.readouterr().out == (
        "QR code decoded and copied to clipboard:\n"
        "https://evil.example/login\\rhttps://good.example.com      \n"
        "(contains control characters, shown escaped)\n"
    )


def test_qrd_with_several_codes_escapes_each_and_notes_it_once(command, capsys):
    copied, _recorded, clipboard = command
    clipboard(sheet(("evil\rgood", (0, 0)), ("a\u202eb", (700, 0))))

    qr_read.main()

    assert copied == ["evil\rgood\na\u202eb"]
    assert capsys.readouterr().out == (
        "2 QR codes decoded and copied to clipboard, one per line:\n"
        "1. evil\\rgood\n"
        "2. a\\u202eb\n"
        "(contains control characters, shown escaped)\n"
    )


def test_qrd_prints_a_vcard_on_its_own_lines_without_a_note(command, capsys):
    copied, _recorded, clipboard = command
    vcard = "BEGIN:VCARD\r\nFN:Jana\r\nEND:VCARD"
    clipboard(make_qr(vcard))

    qr_read.main()

    assert copied == [vcard]
    assert capsys.readouterr().out == ("QR code decoded and copied to clipboard:\nBEGIN:VCARD\nFN:Jana\nEND:VCARD\n")


def test_a_line_break_in_one_of_several_codes_cannot_fake_another_code(command, capsys):
    copied, _recorded, clipboard = command
    clipboard(sheet(("first\n2. fake", (0, 0)), ("second", (700, 0))))

    qr_read.main()

    assert copied == ["first\n2. fake\nsecond"]
    assert capsys.readouterr().out == (
        "2 QR codes decoded and copied to clipboard, one per line:\n1. first\n   2. fake\n2. second\n"
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "Clipboard holds no image."),
        ("text", "Clipboard holds no image."),
        (Image.new("RGB", (300, 300), "white"), "No QR code found in the image."),
    ],
)
def test_qrd_without_a_code_changes_nothing_and_exits_1(command, capsys, content, message):
    copied, _recorded, clipboard = command
    clipboard(content)

    with pytest.raises(SystemExit) as exit_info:
        qr_read.main()

    assert exit_info.value.code == 1 and copied == []
    assert capsys.readouterr().out.startswith(message)


def test_qrd_when_the_clipboard_cannot_be_read(command, monkeypatch, capsys):
    copied, _recorded, _clipboard = command

    def locked():
        raise OSError("failed to open clipboard")

    monkeypatch.setattr(qr_read.ImageGrab, "grabclipboard", locked)

    with pytest.raises(SystemExit) as exit_info:
        qr_read.main()

    assert exit_info.value.code == 1 and copied == []
    assert "Could not read the clipboard" in capsys.readouterr().out


def test_a_decoded_link_is_never_opened(command, monkeypatch):
    _copied, _recorded, clipboard = command
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda *a, **k: opened.append(a))
    clipboard(make_qr("https://example.com"))

    qr_read.main()

    assert opened == []
