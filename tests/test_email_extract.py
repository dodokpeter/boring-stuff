import itertools
import socket
import sys
import threading
import time
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from PIL import Image

from cases.webs import leads_at_national
from cases.wins import email_extract
from tests.msg_files import write_msg


class FakeAttachment:
    def __init__(self, filename, data):
        self._filename = filename
        self.data = data

    def getFilename(self):
        return self._filename


class FakeMessage:
    def __init__(self, sender=None, date=None, subject=None, body=None, html_body=None, attachments=None):
        self.sender = sender
        self.date = date
        self.subject = subject
        self.body = body
        self.htmlBody = html_body
        self.attachments = attachments or []
        self.closed = False

    def close(self):
        self.closed = True


class FakeResponse:
    """A streamed requests response, as download_pdf_link() reads it."""

    def __init__(self, content=b"%PDF-1.4 downloaded", status_code=200, headers=None):
        self.content = content
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=8192):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]

    def close(self):
        pass


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 8, 31, 12, 0, 0)

    monkeypatch.setattr(email_extract, "datetime", FixedDateTime)


def make_image_bytes(color=(255, 0, 0)):
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, "PNG")
    return buffer.getvalue()


# --- pure helper functions ---


def test_extract_sender_name_from_name_and_email():
    assert email_extract.extract_sender_name("Peter Dodok <peter@example.com>") == "Peter Dodok"


def test_extract_sender_name_falls_back_to_raw_value_without_angle_brackets():
    assert email_extract.extract_sender_name("peter@example.com") == "peter@example.com"


def test_extract_sender_name_handles_missing_sender():
    assert email_extract.extract_sender_name(None) == "unknown-sender"


def test_extract_sender_name_strips_quotes():
    assert email_extract.extract_sender_name('"Peter Dodok" <peter@example.com>') == "Peter Dodok"


def test_sanitize_filename_part_removes_invalid_characters():
    assert email_extract.sanitize_filename_part("Some: Name / With * Bad? Chars") == "Some Name  With  Bad Chars"


def test_sanitize_filename_part_falls_back_when_empty():
    assert email_extract.sanitize_filename_part("///") == "unnamed"


def test_extract_email_identity():
    msg = FakeMessage(sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 25), subject="Hello: World")

    assert email_extract.extract_email_identity(msg) == ("Peter Dodok", "2026-08-25", "Hello World")


def test_extract_email_identity_falls_back_for_missing_date_and_subject():
    msg = FakeMessage(sender="Peter Dodok <peter@example.com>", date=None, subject=None)

    assert email_extract.extract_email_identity(msg) == ("Peter Dodok", "unknown-date", "no-subject")


def test_classify_attachment_pdf():
    assert email_extract.classify_attachment(FakeAttachment("invoice.PDF", b"")) == "pdf"


def test_classify_attachment_image():
    assert email_extract.classify_attachment(FakeAttachment("photo.jpg", b"")) == "image"


def test_classify_attachment_other():
    assert email_extract.classify_attachment(FakeAttachment("notes.docx", b"")) is None


def test_find_pdf_links_extracts_urls_from_text():
    text = 'See https://example.com/report.pdf for details, or "https://example.com/other.pdf" here.'
    assert email_extract.find_pdf_links(text) == [
        "https://example.com/report.pdf",
        "https://example.com/other.pdf",
    ]


def test_find_pdf_links_returns_empty_for_no_links():
    assert email_extract.find_pdf_links("no links here") == []


def test_find_pdf_links_deduplicates_repeated_urls():
    text = "https://example.com/a.pdf and again https://example.com/a.pdf and https://example.com/b.pdf"
    assert email_extract.find_pdf_links(text) == [
        "https://example.com/a.pdf",
        "https://example.com/b.pdf",
    ]


def test_find_pdf_links_handles_none():
    assert email_extract.find_pdf_links(None) == []


def test_unique_path_returns_original_when_free(tmp_path):
    target = tmp_path / "file.pdf"
    assert email_extract.unique_path(target) == target


def test_unique_path_appends_counter_on_collision(tmp_path):
    (tmp_path / "file.pdf").write_bytes(b"")
    (tmp_path / "file (1).pdf").write_bytes(b"")

    assert email_extract.unique_path(tmp_path / "file.pdf") == tmp_path / "file (2).pdf"


def test_gather_searchable_text_combines_body_and_html():
    msg = FakeMessage(body="plain text body", html_body=b"<p>html body</p>")
    text = email_extract.gather_searchable_text(msg)
    assert "plain text body" in text
    assert "html body" in text


def test_validate_drop_folder_name_rejects_path_separators():
    with pytest.raises(ValueError):
        email_extract.validate_drop_folder_name("some/path")
    with pytest.raises(ValueError):
        email_extract.validate_drop_folder_name("some\\path")


def test_validate_drop_folder_name_accepts_plain_name():
    email_extract.validate_drop_folder_name("emails-to-process")  # does not raise


# --- save_bytes_if_new (the duplicate-content check) ---


def test_save_bytes_if_new_writes_when_nothing_matches(tmp_path):
    target, is_new = email_extract.save_bytes_if_new(b"content", tmp_path, "2026-08-31 Sender", ".pdf")

    assert is_new is True
    assert target == tmp_path / "2026-08-31 Sender.pdf"
    assert target.read_bytes() == b"content"


def test_save_bytes_if_new_reuses_existing_identical_content(tmp_path):
    existing = tmp_path / "2026-08-31 Sender.pdf"
    existing.write_bytes(b"same content")

    target, is_new = email_extract.save_bytes_if_new(b"same content", tmp_path, "2026-08-31 Sender", ".pdf")

    assert is_new is False
    assert target == existing
    assert len(list(tmp_path.iterdir())) == 1  # nothing new was written


def test_save_bytes_if_new_writes_a_new_file_when_content_differs(tmp_path):
    (tmp_path / "2026-08-31 Sender.pdf").write_bytes(b"old content")

    target, is_new = email_extract.save_bytes_if_new(b"new content", tmp_path, "2026-08-31 Sender", ".pdf")

    assert is_new is True
    assert target == tmp_path / "2026-08-31 Sender (1).pdf"


def test_save_bytes_if_new_ignores_files_with_different_suffix(tmp_path):
    (tmp_path / "2026-08-31 Sender.jpg").write_bytes(b"same content")

    target, is_new = email_extract.save_bytes_if_new(b"same content", tmp_path, "2026-08-31 Sender", ".pdf")

    assert is_new is True
    assert target == tmp_path / "2026-08-31 Sender.pdf"


# --- attachment/link saving ---


def test_save_pdf_attachment_writes_file(tmp_path):
    attachment = FakeAttachment("invoice.pdf", b"%PDF-1.4 fake content")

    target, is_new = email_extract.save_pdf_attachment(attachment, tmp_path, "2026-08-31 Sender")

    assert is_new is True
    assert target == tmp_path / "2026-08-31 Sender.pdf"
    assert target.read_bytes() == b"%PDF-1.4 fake content"


def test_save_pdf_attachment_deduped_on_repeat_call(tmp_path):
    attachment = FakeAttachment("invoice.pdf", b"%PDF-1.4 fake content")

    first, first_is_new = email_extract.save_pdf_attachment(attachment, tmp_path, "2026-08-31 Sender")
    second, second_is_new = email_extract.save_pdf_attachment(attachment, tmp_path, "2026-08-31 Sender")

    assert first_is_new is True
    assert second_is_new is False
    assert first == second
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_save_images_and_build_pdf(tmp_path):
    attachments = [
        FakeAttachment("one.png", make_image_bytes((255, 0, 0))),
        FakeAttachment("two.png", make_image_bytes((0, 255, 0))),
    ]

    image_results, pdf_result = email_extract.save_images_and_build_pdf(attachments, tmp_path, "2026-08-31 Sender")

    assert [path for path, _is_new in image_results] == [
        tmp_path / "2026-08-31 Sender.png",
        tmp_path / "2026-08-31 Sender (1).png",
    ]
    assert all(is_new for _path, is_new in image_results)
    for path, _is_new in image_results:
        assert path.exists()

    pdf_path, pdf_is_new = pdf_result
    assert pdf_path == tmp_path / "2026-08-31 Sender.pdf"
    assert pdf_is_new is True
    assert pdf_path.exists()


def test_save_images_and_build_pdf_dedupes_identical_images(tmp_path):
    same_image = make_image_bytes()
    attachments = [FakeAttachment("one.png", same_image), FakeAttachment("two.png", same_image)]

    image_results, _pdf_result = email_extract.save_images_and_build_pdf(attachments, tmp_path, "2026-08-31 Sender")

    assert [path for path, _is_new in image_results] == [
        tmp_path / "2026-08-31 Sender.png",
        tmp_path / "2026-08-31 Sender.png",
    ]
    assert [is_new for _path, is_new in image_results] == [True, False]
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_find_pdf_links_limits_the_length_of_a_link():
    longest = f"https://{'a' * 2048}.pdf"

    assert email_extract.find_pdf_links(f"See {longest} here") == [longest]
    assert email_extract.find_pdf_links(f"See https://{'a' * 2049}.pdf here") == []


def test_find_pdf_links_stays_fast_for_a_long_body():
    started = time.monotonic()

    assert email_extract.find_pdf_links("http://" * 30_000) == []

    assert time.monotonic() - started < 10


def test_download_pdf_link_writes_file(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, timeout, stream, allow_redirects):
        calls.append((url, timeout, stream, allow_redirects))
        return FakeResponse()

    monkeypatch.setattr(leads_at_national, "checked_get", fake_get)

    # .example resolves to a public address in the tests (conftest FAKE_DNS)
    target, is_new = email_extract.download_pdf_link("https://example.example/f.pdf", tmp_path, "2026-08-31 Sender")

    assert is_new is True
    assert target == tmp_path / "2026-08-31 Sender.pdf"
    assert target.read_bytes() == b"%PDF-1.4 downloaded"
    assert calls == [("https://example.example/f.pdf", 30, True, False)]


# --- process_message_file ---


def test_process_message_file_saves_pdf_attachment(tmp_path, monkeypatch):
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 31),
        subject="Invoice",
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    saved, sender_name, sent_date_str, subject = email_extract.process_message_file(tmp_path / "email.msg", tmp_path)

    assert saved == [tmp_path / "2026-08-31 Peter Dodok.pdf"]
    assert (sender_name, sent_date_str, subject) == ("Peter Dodok", "2026-08-31", "Invoice")
    assert msg.closed is True


def test_process_message_file_saves_images_and_combined_pdf(tmp_path, monkeypatch):
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 31),
        attachments=[FakeAttachment("photo.jpg", make_image_bytes())],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path)

    assert saved == [
        tmp_path / "2026-08-31 Peter Dodok.jpg",
        tmp_path / "2026-08-31 Peter Dodok.pdf",
    ]


def test_process_message_file_downloads_pdf_link(tmp_path, monkeypatch):
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 31),
        body="Report here: https://example.example/report.pdf",
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    monkeypatch.setattr(leads_at_national, "checked_get", lambda url, **kwargs: FakeResponse())

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path, "on")

    assert saved == [tmp_path / "2026-08-31 Peter Dodok.pdf"]


def test_process_message_file_continues_when_download_fails(tmp_path, monkeypatch, capsys):
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 31),
        body="Report here: https://example.example/report.pdf",
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    def raise_connection_error(url, **kwargs):
        raise requests.exceptions.ConnectionError("boom")

    monkeypatch.setattr(leads_at_national, "checked_get", raise_connection_error)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path, "on")

    assert saved == []
    assert "Could not download" in capsys.readouterr().out


def test_process_message_file_returns_empty_when_nothing_to_extract(tmp_path, monkeypatch):
    msg = FakeMessage(sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 31))
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path)
    assert saved == []


def test_process_message_file_uses_unknown_date_when_missing(tmp_path, monkeypatch):
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=None,
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path)

    assert saved == [tmp_path / "unknown-date Peter Dodok.pdf"]


def test_process_message_file_only_downloads_a_repeated_link_once(tmp_path, monkeypatch):
    """Regression test: a real email had one PDF attachment and a link to
    that same PDF repeated 3 times across the plain-text and HTML bodies -
    it must not trigger 3 separate downloads (or 3 duplicate output files),
    just the one for the de-duplicated link (whose content then matches the
    attachment already saved, so it doesn't add a second output file)."""
    link = "https://example.example/report.pdf"
    same_content = b"%PDF-1.4 same content"
    msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 31),
        attachments=[FakeAttachment("report.pdf", same_content)],
        body=f"See {link}",
        html_body=f"<a href='{link}'>See {link}</a>".encode(),
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse(same_content)

    monkeypatch.setattr(leads_at_national, "checked_get", fake_get)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path, "on")

    assert calls == [link]  # de-duplicated to a single download, not 3
    assert saved == [tmp_path / "2026-08-31 Peter Dodok.pdf"]  # download matched the attachment - no 2nd file
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_process_message_file_does_not_duplicate_already_saved_attachment(tmp_path, monkeypatch, capsys):
    def make_msg():
        return FakeMessage(
            sender="Peter Dodok <peter@example.com>",
            date=datetime(2026, 8, 31),
            subject="Invoice",
            attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4 same content")],
        )

    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: make_msg())

    first_saved, *_ = email_extract.process_message_file(tmp_path / "email1.msg", tmp_path)
    second_saved, *_ = email_extract.process_message_file(tmp_path / "email2.msg", tmp_path)

    assert first_saved == [tmp_path / "2026-08-31 Peter Dodok.pdf"]
    assert second_saved == []  # already there - nothing new
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    assert "Duplicate, already saved as" in capsys.readouterr().out


# --- issue #152 regressions ---


def test_processed_filename_truncates_a_long_subject():
    name = email_extract.processed_filename("2026-08-31", "Peter Dodok", "2026-08-25", "x" * 300)

    assert len(name) <= email_extract.MAX_PROCESSED_NAME_LENGTH
    assert name.startswith("2026-08-31 Peter Dodok 2026-08-25 ")
    assert name.endswith(".msg")


@pytest.mark.parametrize("folder_length", [20, 100, 200])
def test_the_processed_name_leaves_room_for_the_folder(folder_length):
    folder = "f" * folder_length

    length = email_extract.processed_name_length(folder)
    name = email_extract.processed_filename("2026-08-31", "Peter Dodok", "2026-08-25", "x" * 300, length)

    assert len(name) == length
    assert len(folder) + 1 + len(name) <= email_extract.MAX_PDF_PATH


def test_processed_filename_truncates_a_long_sender_too():
    name = email_extract.processed_filename("2026-08-31", "y" * 300, "2026-08-25", "Hello")

    assert len(name) <= email_extract.MAX_PROCESSED_NAME_LENGTH
    assert name.endswith(" 2026-08-25 Hello.msg")


def test_save_images_and_build_pdf_dedupes_the_combined_pdf_on_repeat(tmp_path, monkeypatch):
    """The combined PDF used to carry Pillow's current-time metadata, so
    the same images saved again hashed differently and a second PDF was
    written instead of being recognised as a duplicate. Here every look at
    the clock is a minute later than the one before."""
    real_gmtime = time.gmtime
    clock = itertools.count(1_800_000_000, 60)
    monkeypatch.setattr(time, "gmtime", lambda *seconds: real_gmtime(*(seconds or (next(clock),))))
    attachments = [FakeAttachment("one.png", make_image_bytes())]

    _images, first_pdf = email_extract.save_images_and_build_pdf(attachments, tmp_path, "2026-08-31 Sender")
    _images, second_pdf = email_extract.save_images_and_build_pdf(attachments, tmp_path, "2026-08-31 Sender")

    assert first_pdf[1] is True
    assert second_pdf == (first_pdf[0], False)
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_download_pdf_link_refuses_a_private_host_without_fetching(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(leads_at_national, "checked_get", lambda url, **kwargs: calls.append(url))

    with pytest.raises(requests.exceptions.RequestException):
        email_extract.download_pdf_link("http://127.0.0.1:8080/secret.pdf", tmp_path, "2026-08-31 Sender")

    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_download_pdf_link_refuses_a_redirect_to_a_private_host(tmp_path, monkeypatch):
    def fake_get(url, **kwargs):
        return FakeResponse(b"", status_code=302, headers={"Location": "http://192.168.1.1/secret.pdf"})

    monkeypatch.setattr(leads_at_national, "checked_get", fake_get)

    with pytest.raises(requests.exceptions.RequestException):
        email_extract.download_pdf_link("https://example.example/f.pdf", tmp_path, "2026-08-31 Sender")

    assert list(tmp_path.iterdir()) == []


def test_download_pdf_link_rejects_a_body_that_is_not_a_pdf(tmp_path, monkeypatch):
    monkeypatch.setattr(leads_at_national, "checked_get", lambda url, **kwargs: FakeResponse(b"<html>not a pdf</html>"))

    with pytest.raises(requests.exceptions.RequestException, match="did not return a PDF"):
        email_extract.download_pdf_link("https://example.example/f.pdf", tmp_path, "2026-08-31 Sender")

    assert list(tmp_path.iterdir()) == []


def test_download_pdf_link_rejects_an_oversized_body(tmp_path, monkeypatch):
    monkeypatch.setattr(email_extract, "MAX_PDF_DOWNLOAD_BYTES", 10)
    monkeypatch.setattr(
        leads_at_national, "checked_get", lambda url, **kwargs: FakeResponse(b"%PDF-1.4 more than ten bytes")
    )

    with pytest.raises(requests.exceptions.RequestException, match="larger than"):
        email_extract.download_pdf_link("https://example.example/f.pdf", tmp_path, "2026-08-31 Sender")

    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def slow_server(monkeypatch):
    """slow_server(start) is the address of a local server that sends `start`
    at once and then one byte at a time, without end."""
    finished = threading.Event()
    listeners = []

    def serve(listener, start):
        try:
            connection, _address = listener.accept()
            with connection:
                connection.recv(65536)
                connection.sendall(start)
                while not finished.wait(0.05):
                    connection.sendall(b"x")
        except OSError:
            pass  # the client or the test has gone

    def make(start):
        listener = socket.create_server(("127.0.0.1", 0))
        listeners.append(listener)
        threading.Thread(target=serve, args=(listener, start), daemon=True).start()
        return f"http://127.0.0.1:{listener.getsockname()[1]}/f.pdf"

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    # Only here: public_get would refuse this address.
    monkeypatch.setattr(email_extract, "public_get", requests.get)
    yield make
    finished.set()
    for listener in listeners:
        listener.close()


@pytest.mark.parametrize(
    "start",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n%PDF-1.4 ",
        b"HTTP/1.1 200 OK\r\nX-Slow: ",
    ],
    ids=["body", "headers"],
)
def test_download_pdf_link_gives_up_on_a_server_that_drips(tmp_path, monkeypatch, slow_server, start):
    monkeypatch.setattr(email_extract, "PDF_DOWNLOAD_DEADLINE_SECONDS", 0.5)
    started = time.monotonic()

    with pytest.raises(requests.exceptions.RequestException, match="took too long"):
        email_extract.download_pdf_link(slow_server(start), tmp_path, "2026-08-31 Sender")

    assert time.monotonic() - started < 10
    assert list(tmp_path.iterdir()) == []


# --- main ---


def test_main_processes_and_renames_processed_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    msg_path = drop_dir / "email.msg"
    msg_path.write_bytes(b"fake msg bytes")

    fake_msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 25),
        subject="Hello: World",
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: fake_msg)

    email_extract.main([])

    output_dir = tmp_path / ".boring-stuff" / "output"
    assert (output_dir / "2026-08-25 Peter Dodok.pdf").exists()

    processed_path = drop_dir / "processed" / "2026-08-31 Peter Dodok 2026-08-25 Hello World.msg"
    assert processed_path.exists()
    assert not msg_path.exists()

    out = capsys.readouterr().out
    assert "Processing: email.msg" in out
    assert "Saved: 2026-08-25 Peter Dodok.pdf" in out
    assert f"Moved to: {processed_path.resolve()}" in out
    assert f"Extracted files are in: {output_dir.resolve()}" in out


def test_main_adds_a_suffix_when_two_emails_rename_to_the_same_processed_name(tmp_path, monkeypatch):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    (drop_dir / "email1.msg").write_bytes(b"fake msg bytes 1")
    (drop_dir / "email2.msg").write_bytes(b"fake msg bytes 2")

    # Two different messages that happen to identify the same way (same
    # sender/date/subject) - e.g. the same email dropped in twice under
    # different filenames.
    messages_by_path = {
        str(drop_dir / "email1.msg"): FakeMessage(
            sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 25), subject="Hello"
        ),
        str(drop_dir / "email2.msg"): FakeMessage(
            sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 25), subject="Hello"
        ),
    }
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: messages_by_path[path])

    email_extract.main([])

    processed_dir = drop_dir / "processed"
    assert (processed_dir / "2026-08-31 Peter Dodok 2026-08-25 Hello.msg").exists()
    assert (processed_dir / "2026-08-31 Peter Dodok 2026-08-25 Hello (1).msg").exists()


def test_main_reports_when_no_messages_found(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    email_extract.main([])

    out = capsys.readouterr().out
    assert "No .msg files found" in out
    boring_stuff_dir = (tmp_path / ".boring-stuff").resolve()
    assert f"Drop folder:      {boring_stuff_dir / 'emails-to-process'}" in out
    assert f"Output folder:    {boring_stuff_dir / 'output'}" in out
    assert f"Processed folder: {boring_stuff_dir / 'emails-to-process' / 'processed'}" in out
    assert "Extracted files are in" not in out


def test_main_reports_and_still_moves_file_when_duplicate(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    output_dir = tmp_path / ".boring-stuff" / "output"
    output_dir.mkdir(parents=True)
    (output_dir / "2026-08-25 Peter Dodok.pdf").write_bytes(b"%PDF-1.4")

    msg_path = drop_dir / "email.msg"
    msg_path.write_bytes(b"fake msg bytes")
    fake_msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 25),
        subject="Hello",
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: fake_msg)

    email_extract.main([])

    assert len(list(output_dir.glob("*.pdf"))) == 1  # still just the one
    assert not msg_path.exists()  # moved anyway, so it's not reprocessed next run

    out = capsys.readouterr().out
    assert "Duplicate, already saved as" in out
    assert "Nothing new to extract." in out


def test_main_continues_after_a_processing_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    (drop_dir / "broken.msg").write_bytes(b"")

    def raise_error(path):
        raise ValueError("corrupt file")

    monkeypatch.setattr(email_extract.extract_msg, "Message", raise_error)

    email_extract.main([])

    assert "Failed to process broken.msg" in capsys.readouterr().out
    assert (drop_dir / "broken.msg").exists()  # left in place, not moved


def test_main_exits_cleanly_when_config_cannot_be_obtained(monkeypatch, capsys):
    def raise_missing(*args, **kwargs):
        raise email_extract.MissingConfigError("dropFolderName is not configured, and no terminal is attached.")

    monkeypatch.setattr(email_extract, "load_config_value", raise_missing)

    with pytest.raises(SystemExit):
        email_extract.main([])

    assert "not configured" in capsys.readouterr().out


# --- a file or a folder: PDFs next to the emails (issue #188) ---

SENT = datetime(2026, 12, 30, 9, 15, tzinfo=UTC)


@pytest.fixture
def mail(tmp_path):
    folder = tmp_path / "mail"
    folder.mkdir()
    return folder


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_in_place_saves_every_pdf_attachment_next_to_the_untouched_msg(mail, tmp_path, monkeypatch, capsys):
    def no_config(*args, **kwargs):
        raise AssertionError("the drop folder isn't needed for a given path")

    monkeypatch.setattr(email_extract, "load_config_value", no_config)
    msg = write_msg(mail / "Invoice 5.msg", SENT, [("A.pdf", b"%PDF a"), ("B.PDF", b"%PDF b"), ("c.docx", b"x")])
    before = msg.read_bytes()

    email_extract.main([str(msg)])

    assert names(mail) == ["Invoice 5.msg", "Invoice 5_A.pdf", "Invoice 5_B.pdf"]
    assert (mail / "Invoice 5_A.pdf").read_bytes() == b"%PDF a"
    assert (mail / "Invoice 5_B.pdf").read_bytes() == b"%PDF b"
    assert msg.read_bytes() == before
    assert not (tmp_path / ".boring-stuff" / "output").exists()
    assert "PDFs created: 2, already there: 0." in capsys.readouterr().out


def test_in_place_keeps_two_attachments_with_the_same_content_but_other_names(mail):
    write_msg(mail / "m.msg", SENT, [("A2.pdf", b"%PDF"), ("A.pdf", b"%PDF")])

    email_extract.main([str(mail)])

    assert names(mail) == ["m.msg", "m_A.pdf", "m_A2.pdf"]


def test_in_place_folder_processes_only_the_emails_directly_in_it(mail, capsys):
    write_msg(mail / "one.msg", SENT, [("A.pdf", b"%PDF 1")])
    write_msg(mail / "TWO.MSG", SENT, [("A.pdf", b"%PDF 2")])
    write_msg(mail / "none.msg", SENT)
    (mail / "sub").mkdir()
    write_msg(mail / "sub" / "deep.msg", SENT, [("A.pdf", b"%PDF 3")])
    (mail / "other.txt").write_text("x", encoding="utf-8")

    email_extract.main([str(mail)])

    assert names(mail) == ["TWO.MSG", "TWO_A.pdf", "none.msg", "one.msg", "one_A.pdf", "other.txt", "sub"]
    assert names(mail / "sub") == ["deep.msg"]
    assert "Without a PDF or image attachment: 1\n  none.msg" in capsys.readouterr().out


def test_in_place_combines_images_into_one_pdf_and_does_not_save_them(mail):
    images = [("a.png", make_image_bytes()), ("b.png", make_image_bytes((0, 0, 255)))]
    write_msg(mail / "m.msg", SENT, images)

    email_extract.main([str(mail)])

    assert names(mail) == ["m.msg", "m_images.pdf"]
    assert (mail / "m_images.pdf").read_bytes().count(b"/Type /Page\n") == 2


def test_in_place_run_again_later_creates_nothing_new(mail, monkeypatch, capsys):
    write_msg(mail / "m.msg", SENT, [("A.pdf", b"%PDF"), ("a.png", make_image_bytes())])
    email_extract.main([str(mail)])
    first = names(mail)
    real_gmtime = time.gmtime
    later = time.time() + 3600
    monkeypatch.setattr(time, "gmtime", lambda seconds=None: real_gmtime(later if seconds is None else seconds))

    email_extract.main([str(mail)])

    assert names(mail) == first
    assert "PDFs created: 0, already there: 2." in capsys.readouterr().out


def test_in_place_never_overwrites_a_different_pdf(mail):
    (mail / "m_A.pdf").write_bytes(b"mine")
    write_msg(mail / "m.msg", SENT, [("A.pdf", b"%PDF")])

    email_extract.main([str(mail)])

    assert (mail / "m_A.pdf").read_bytes() == b"mine"
    assert (mail / "m_A (1).pdf").read_bytes() == b"%PDF"


def test_in_place_goes_on_after_a_broken_email_and_a_broken_image(mail, capsys):
    (mail / "broken.msg").write_bytes(b"not an email")
    write_msg(mail / "image.msg", SENT, [("bad.png", b"not an image"), ("A.pdf", b"%PDF")])
    write_msg(mail / "z.msg", SENT, [("Z.pdf", b"%PDF")])

    with pytest.raises(SystemExit) as stopped:
        email_extract.main([str(mail)])

    assert stopped.value.code == 1
    assert (mail / "image_A.pdf").exists()
    assert (mail / "z_Z.pdf").exists()
    assert "Failed: 2\n  broken.msg\n  image.msg" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("..\\..\\evil.pdf", "evil"),
        ("../../evil.pdf", "evil"),
        ("C:\\Windows\\x.pdf", "x"),
        ("a:b?.pdf", "ab"),
        ("fdp\u202eexe.pdf", "fdpexe"),
        ("report .pdf", "report"),
        ("???.pdf", "unnamed"),
    ],
)
def test_attachment_stem_is_safe(name, stem):
    assert email_extract.attachment_stem(FakeAttachment(name, b"")) == stem


@pytest.mark.parametrize(("msg_name", "attachment"), [("m", "a" * 400), ("m" * 200, "a" * 200), ("m" * 240, "a")])
def test_pdf_path_is_shortened_to_fit_windows(msg_name, attachment):
    folder = Path("C:/" + "f" * 60)
    path = email_extract.pdf_path_for(folder / f"{msg_name}.msg", attachment)

    assert path.parent == folder
    assert path.suffix == ".pdf"
    assert len(str(path)) <= email_extract.MAX_PDF_PATH


def test_path_that_does_not_exist_or_is_not_an_email_exits_non_zero(mail, capsys):
    (mail / "a.txt").write_text("x", encoding="utf-8")
    for name in ("nope.msg", "a.txt"):
        with pytest.raises(SystemExit) as stopped:
            email_extract.main([str(mail / name)])
        assert stopped.value.code == 1
    out = capsys.readouterr().out
    assert "does not exist" in out
    assert "is not a .msg file" in out


# --- images as PDF pages ---


def image_file(image, image_format, **options):
    buffer = BytesIO()
    image.save(buffer, image_format, **options)
    buffer.seek(0)
    return buffer


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_a_transparent_image_gets_a_white_background(mode):
    # Black "text" on a transparent background whose hidden color is black too.
    image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    image.putpixel((1, 1), (0, 0, 0, 255))
    if mode == "P":
        palette = Image.new("P", (4, 4), 0)
        palette.putpalette([0, 0, 0, 0, 0, 0])
        palette.putpixel((1, 1), 1)
        source = image_file(palette, "PNG", transparency=0)
    else:
        source = image_file(image.convert(mode), "PNG")

    page = email_extract.open_as_page(source)

    assert page.mode == "RGB"
    assert page.getpixel((0, 0)) == (255, 255, 255)
    assert page.getpixel((1, 1)) == (0, 0, 0)


def test_a_photo_is_turned_the_way_the_camera_held_it():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotated by 90 degrees

    page = email_extract.open_as_page(image_file(Image.new("RGB", (8, 4), "red"), "JPEG", exif=exif))

    assert page.size == (4, 8)


def test_both_modes_prepare_images_the_same_way(tmp_path, monkeypatch):
    opened = []
    real = email_extract.open_as_page
    monkeypatch.setattr(email_extract, "open_as_page", lambda source: opened.append(source) or real(source))
    attachment = FakeAttachment("a.png", make_image_bytes())

    email_extract.save_images_and_build_pdf([attachment], tmp_path, "drop")
    email_extract.extract_next_to(write_msg(tmp_path / "m.msg", SENT, [("a.png", attachment.data)]))

    assert len(opened) == 2


def test_main_processes_a_long_subject_and_truncates_the_processed_name(tmp_path, monkeypatch):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    (drop_dir / "email.msg").write_bytes(b"fake msg bytes")
    fake_msg = FakeMessage(
        sender="Peter Dodok <peter@example.com>",
        date=datetime(2026, 8, 25),
        subject="x" * 300,
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: fake_msg)

    email_extract.main([])

    processed = list((drop_dir / "processed").iterdir())
    assert len(processed) == 1
    assert len(processed[0].name) <= email_extract.MAX_PROCESSED_NAME_LENGTH


def test_main_continues_when_the_processed_move_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")

    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    (drop_dir / "a.msg").write_bytes(b"fake msg bytes a")
    (drop_dir / "b.msg").write_bytes(b"fake msg bytes b")
    monkeypatch.setattr(
        email_extract.extract_msg,
        "Message",
        lambda path: FakeMessage(sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 25), subject="Hi"),
    )

    real_rename = Path.rename

    def flaky_rename(self, target):
        if self.name == "a.msg":
            raise PermissionError("in use")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", flaky_rename)

    email_extract.main([])

    assert (drop_dir / "a.msg").exists()  # left for the next run
    assert not (drop_dir / "b.msg").exists()  # the queue still went on
    assert "Could not move a.msg" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to rename an open file")
def test_an_email_open_in_another_program_is_not_copied(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(email_extract, "load_config_value", lambda *args, **kwargs: "emails-to-process")
    drop_dir = tmp_path / ".boring-stuff" / "emails-to-process"
    drop_dir.mkdir(parents=True)
    (drop_dir / "a.msg").write_bytes(b"fake msg bytes")
    monkeypatch.setattr(
        email_extract.extract_msg,
        "Message",
        lambda path: FakeMessage(sender="Peter Dodok <peter@example.com>", date=datetime(2026, 8, 25), subject="Hi"),
    )

    with open(drop_dir / "a.msg", "rb"):
        email_extract.main([])
        email_extract.main([])

    assert (drop_dir / "a.msg").exists()
    assert list((drop_dir / "processed").iterdir()) == []
    assert "Could not move a.msg" in capsys.readouterr().out


def test_a_very_long_sender_name_does_not_stop_the_files_from_being_saved(tmp_path, monkeypatch):
    msg = FakeMessage(
        sender="y" * 300 + " <peter@example.com>",
        date=datetime(2026, 8, 25),
        attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4")],
    )
    monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: msg)

    saved, *_ = email_extract.process_message_file(tmp_path / "email.msg", tmp_path)

    assert [path.name for path in saved] == [f"2026-08-25 {'y' * email_extract.MAX_SENDER_LENGTH}.pdf"]


# --- PDF links: asking, and the limits per email ---


class Console:
    """A stand-in for sys.stdin; input() is faked separately."""

    def __init__(self, terminal=True):
        self.terminal = terminal

    def isatty(self):
        return self.terminal


@pytest.fixture
def drop(tmp_path, monkeypatch):
    """drop(links, setting) puts one email with an attachment and `links` in the
    drop folder, runs email-extract, and returns (the folder of the command,
    the addresses that were looked up, the addresses that were requested)."""
    monkeypatch.setattr(email_extract.Path, "home", lambda: tmp_path)
    home = tmp_path / ".boring-stuff"
    looked_up, requested = [], []

    def resolve(host, port):
        looked_up.append(host)
        return ["93.184.216.34"]

    def get(url, **kwargs):
        requested.append(url)
        return FakeResponse(b"%PDF-1.4 " + url.encode())

    monkeypatch.setattr(leads_at_national, "resolve", resolve)
    monkeypatch.setattr(leads_at_national, "checked_get", get)

    def run(links, setting=None):
        (home / "emails-to-process").mkdir(parents=True)
        (home / "emails-to-process" / "a.msg").write_bytes(b"fake msg bytes")
        config = "outlook:\n  dropFolderName: emails-to-process\n"
        (home / "BoringStuff.yml").write_text(
            config + (f"  pdfLinks: {setting}\n" if setting else ""), encoding="utf-8"
        )
        message = FakeMessage(
            sender="Peter Dodok <peter@example.com>",
            date=datetime(2026, 8, 25),
            subject="Hi",
            body=" ".join(links),
            attachments=[FakeAttachment("invoice.pdf", b"%PDF-1.4 attachment")],
        )
        monkeypatch.setattr(email_extract.extract_msg, "Message", lambda path: message)
        email_extract.main([])
        # Whatever happens to the links, the email itself is done.
        assert len(list((home / "emails-to-process" / "processed").iterdir())) == 1
        assert (home / "output" / "2026-08-25 Peter Dodok.pdf").read_bytes() == b"%PDF-1.4 attachment"
        return home, looked_up, requested

    return run


def pdf_links(count):
    return [f"https://portal.example/{number}.pdf" for number in range(1, count + 1)]


def test_at_most_ten_links_of_an_email_are_downloaded(drop, capsys):
    links = pdf_links(15)

    _home, _looked_up, requested = drop(links, "on")

    assert requested == links[:10]
    skipped = capsys.readouterr().out.split("Skipped 5 - at most 10 links")[1]
    assert [link for link in links if f"{link}\n" in skipped] == links[10:]


def test_when_the_time_for_an_email_is_over_the_other_links_are_skipped(drop, monkeypatch, capsys):
    clock = [1000.0]
    given = []

    def download(url, output_dir, base_name, seconds):
        given.append(seconds)
        clock[0] += seconds
        raise requests.exceptions.RequestException(f"download of {url} took too long")

    monkeypatch.setattr(email_extract, "EMAIL_DOWNLOAD_SECONDS", 100)
    monkeypatch.setattr(email_extract, "download_pdf_link", download)
    monkeypatch.setattr(email_extract, "time", SimpleNamespace(monotonic=lambda: clock[0], gmtime=time.gmtime))
    links = pdf_links(5)

    drop(links, "on")

    assert given == [60, 40]
    skipped = capsys.readouterr().out.split("Skipped 3 - the 100 seconds")[1]
    assert [link for link in links if f"{link}\n" in skipped] == links[2:]


def test_very_many_skipped_links_are_not_all_listed(drop, capsys):
    drop(pdf_links(300), "off")

    output = capsys.readouterr().out
    assert output.count("https://portal.example/") == 10
    assert "... and 290 more" in output


@pytest.mark.parametrize("answer", ["y", "yes"])
def test_links_are_downloaded_after_a_yes(drop, monkeypatch, answer):
    asked = []
    monkeypatch.setattr(sys, "stdin", Console())
    monkeypatch.setattr("builtins.input", lambda question: asked.append(question) or answer)
    links = pdf_links(3)

    _home, _looked_up, requested = drop(links)

    assert requested == links
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("setting", "console", "answer"),
    [
        (None, Console(), "n"),
        ("ask", Console(), ""),
        ("off", Console(), None),
        ("ask", Console(terminal=False), None),
        ("ask", None, None),
    ],
    ids=["no", "enter", "off", "not a terminal", "no console"],
)
def test_without_a_yes_nothing_touches_the_network(drop, monkeypatch, capsys, setting, console, answer):
    def reply(_question):
        assert answer is not None, "asked although nobody can answer"
        return answer

    monkeypatch.setattr(sys, "stdin", console)
    monkeypatch.setattr("builtins.input", reply)
    links = pdf_links(2)

    _home, looked_up, requested = drop(links, setting)

    assert (looked_up, requested) == ([], [])
    output = capsys.readouterr().out
    assert all(link in output for link in links)


def test_on_downloads_without_asking(drop, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _question: pytest.fail("asked although the setting is on"))

    _home, _looked_up, requested = drop(pdf_links(1), "on")

    assert requested == pdf_links(1)


def test_a_wrong_setting_warns_and_asks(drop, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(sys, "stdin", Console())
    monkeypatch.setattr("builtins.input", lambda question: asked.append(question) or "")

    _home, _looked_up, requested = drop(pdf_links(1), "maybe")

    assert len(asked) == 1 and requested == []
    assert "outlook.pdfLinks: 'maybe' must be ask, on or off" in capsys.readouterr().out


@pytest.mark.parametrize("setting", ["off", "on"])
def test_invisible_characters_of_a_link_are_not_printed(drop, monkeypatch, capsys, setting):
    def fail(url, **kwargs):
        raise requests.exceptions.ConnectionError(f"no answer from {url}")

    monkeypatch.setattr(leads_at_national, "checked_get", fail)

    drop(["https://portal.example/\x1b[2Ja\u202eb.pdf"], setting)

    output = capsys.readouterr().out
    assert "https://portal.example/[2Jab.pdf" in output
    assert "\x1b" not in output and "\u202e" not in output
