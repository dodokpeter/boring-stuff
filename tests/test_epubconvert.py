# epubconvert (issue #143): EPUB -> PDF and Markdown with calibre's
# ebook-convert. Unit tests fake calibre; one real conversion runs where
# calibre is installed.

import subprocess
import zipfile
from pathlib import Path

import pytest

from cases.wins import epubconvert
from core.programs import program_file_name


@pytest.fixture
def book(tmp_path):
    path = tmp_path / "Kniha.epub"
    path.write_bytes(b"epub")
    return path


@pytest.fixture
def calibre(monkeypatch):
    """A fake ebook-convert: writes '<output> from <book>' and records the call."""
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        Path(command[2]).write_text(f"converted {Path(command[1]).name}", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "done", "")

    monkeypatch.setattr(epubconvert, "find_ebook_convert", lambda: "ebook-convert")
    monkeypatch.setattr(epubconvert.subprocess, "run", run)
    return calls


def test_both_files_are_made_next_to_the_book(book, calibre, capsys):
    assert epubconvert.main([str(book)]) == 0

    assert (book.parent / "Kniha.pdf").read_text(encoding="utf-8") == "converted Kniha.epub"
    assert (book.parent / "Kniha.md").is_file()
    assert book.read_bytes() == b"epub"  # the book is never touched
    pdf, md = calibre
    assert pdf[2].endswith(".pdf") and pdf[3:] == ["--paper-size", "a4"]
    assert md[2].endswith(".txt") and "--txt-output-formatting" in md and "markdown" in md
    assert "--keep-image-references" not in md  # text only, no images
    assert "saved Kniha.pdf" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("option", "made", "not_made"), [("--pdf", "Kniha.pdf", "Kniha.md"), ("--md", "Kniha.md", "Kniha.pdf")]
)
def test_one_format_only(book, calibre, option, made, not_made):
    assert epubconvert.main([option, str(book)]) == 0
    assert (book.parent / made).is_file()
    assert not (book.parent / not_made).exists()
    assert len(calibre) == 1


def test_an_existing_file_is_never_overwritten(book, calibre):
    (book.parent / "Kniha.pdf").write_text("mine", encoding="utf-8")

    assert epubconvert.main(["--pdf", str(book)]) == 0

    assert (book.parent / "Kniha.pdf").read_text(encoding="utf-8") == "mine"
    assert (book.parent / "Kniha (1).pdf").is_file()


def test_several_books(tmp_path, calibre):
    books = []
    for name in ("a.epub", "b.EPUB"):
        (tmp_path / name).write_bytes(b"epub")
        books.append(str(tmp_path / name))
    assert epubconvert.main(["--md", *books]) == 0
    assert (tmp_path / "a.md").is_file() and (tmp_path / "b.md").is_file()


def test_a_file_that_is_not_an_epub_is_refused_and_the_rest_converted(tmp_path, book, calibre, capsys):
    other = tmp_path / "notes.txt"
    other.write_text("x", encoding="utf-8")

    assert epubconvert.main(["--pdf", str(other), str(tmp_path / "missing.epub"), str(book)]) == 1

    out = capsys.readouterr().out
    assert "notes.txt' is not an .epub file" in out and "missing.epub' is not an .epub file" in out
    assert (book.parent / "Kniha.pdf").is_file()


def test_a_failed_conversion_shows_calibres_last_lines(book, monkeypatch, capsys):
    monkeypatch.setattr(epubconvert, "find_ebook_convert", lambda: "ebook-convert")
    output = "\n".join(f"line {n}" for n in range(1, 11))
    monkeypatch.setattr(
        epubconvert.subprocess, "run", lambda command, **_k: subprocess.CompletedProcess(command, 1, output, "")
    )

    assert epubconvert.main(["--pdf", str(book)]) == 1

    out = capsys.readouterr().out
    assert "not converted to PDF - line 6" in out and "line 10" in out and "line 5\n" not in out
    assert not (book.parent / "Kniha.pdf").exists()


def test_a_drm_book_says_so(book, monkeypatch, capsys):
    monkeypatch.setattr(epubconvert, "find_ebook_convert", lambda: "ebook-convert")
    monkeypatch.setattr(
        epubconvert.subprocess,
        "run",
        lambda command, **_k: subprocess.CompletedProcess(command, 1, "", "DRMError: The book has DRM"),
    )
    assert epubconvert.main(["--md", str(book)]) == 1
    assert "protected by DRM" in capsys.readouterr().out


def test_without_calibre_it_says_how_to_install_it(book, monkeypatch, capsys):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(epubconvert, "CALIBRE_PATH", book.parent / "nowhere.exe")

    assert epubconvert.main(["--pdf", str(book)]) == 1
    assert "winget install calibre.calibre" in capsys.readouterr().out


def test_calibre_is_found_in_its_install_folder_first(tmp_path, monkeypatch):
    exe = tmp_path / "Calibre2" / "ebook-convert.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / program_file_name("ebook-convert")).write_bytes(b"")
    (on_path / program_file_name("ebook-convert")).chmod(0o755)  # Linux: only an executable counts
    monkeypatch.setenv("PATH", str(on_path))
    monkeypatch.setattr(epubconvert, "CALIBRE_PATH", exe)
    assert epubconvert.find_ebook_convert() == str(exe)


def test_calibre_on_path_is_found_when_not_in_its_install_folder(tmp_path, monkeypatch):
    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / program_file_name("ebook-convert")).write_bytes(b"")
    (on_path / program_file_name("ebook-convert")).chmod(0o755)  # Linux: only an executable counts
    monkeypatch.setenv("PATH", str(on_path))
    monkeypatch.setattr(epubconvert, "CALIBRE_PATH", tmp_path / "nowhere.exe")
    assert epubconvert.find_ebook_convert() == str(on_path / program_file_name("ebook-convert"))


@pytest.mark.parametrize("planted", ["ebook-convert.cmd", "ebook-convert.bat", "PROGRAM"])
@pytest.mark.parametrize("path_entry", ["", ".", "CWD"])
def test_a_program_planted_next_to_the_book_is_never_run(tmp_path, monkeypatch, planted, path_entry):
    """Explorer starts the command in the book's folder - nothing there counts."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / (program_file_name("ebook-convert") if planted == "PROGRAM" else planted)).write_bytes(b"")
    monkeypatch.setenv("PATH", str(tmp_path) if path_entry == "CWD" else path_entry)
    monkeypatch.setattr(epubconvert, "CALIBRE_PATH", tmp_path / "nowhere" / "ebook-convert.exe")
    with pytest.raises(epubconvert.ConversionError, match="winget install"):
        epubconvert.find_ebook_convert()


def test_a_file_that_cannot_be_saved_is_reported_and_the_next_book_still_converted(
    tmp_path, calibre, monkeypatch, capsys
):
    first, second = tmp_path / "Prva.epub", tmp_path / "Druha.epub"
    first.write_bytes(b"epub")
    second.write_bytes(b"epub")
    real_move = epubconvert.shutil.move

    def move(source, target):
        if Path(target).stem == "Prva":
            raise PermissionError("Access is denied")
        return real_move(source, target)

    monkeypatch.setattr(epubconvert.shutil, "move", move)

    assert epubconvert.main(["--pdf", str(first), str(second)]) == 1
    out = capsys.readouterr().out
    assert "Prva.epub: not converted to PDF - could not save Prva.pdf: Access is denied" in out
    assert (tmp_path / "Druha.pdf").is_file()


def test_calibre_that_cannot_start_is_reported(book, monkeypatch, capsys):
    monkeypatch.setattr(epubconvert, "find_ebook_convert", lambda: "ebook-convert")

    def run(_command, **_kwargs):
        raise OSError("not a valid Win32 application")

    monkeypatch.setattr(epubconvert.subprocess, "run", run)
    assert epubconvert.main(["--md", str(book)]) == 1
    assert "could not start calibre: not a valid Win32 application" in capsys.readouterr().out


def make_epub(path):
    """A minimal valid EPUB 3 with one chapter."""
    with zipfile.ZipFile(path, "w") as epub:
        epub.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        epub.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        epub.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">test-book</dc:identifier>'
            "<dc:title>Testovacia kniha</dc:title><dc:language>sk</dc:language>"
            '<meta property="dcterms:modified">2026-12-18T00:00:00Z</meta></metadata>'
            '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        epub.writestr(
            "OEBPS/nav.xhtml",
            '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            '<body><nav epub:type="toc"><ol><li><a href="c1.xhtml">Kapitola</a></li></ol></nav></body></html>',
        )
        epub.writestr(
            "OEBPS/c1.xhtml",
            '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Kapitola</title></head>'
            "<body><h1>Prvá kapitola</h1><p>Toto je <b>tučný</b> text knihy.</p></body></html>",
        )


def calibre_installed():
    try:
        epubconvert.find_ebook_convert()
    except epubconvert.ConversionError:
        return False
    return True


@pytest.mark.skipif(not calibre_installed(), reason="calibre is not installed")
def test_a_real_book_is_converted(tmp_path):
    book = tmp_path / "Testovacia kniha.epub"
    make_epub(book)

    assert epubconvert.main([str(book)]) == 0

    assert (tmp_path / "Testovacia kniha.pdf").read_bytes().startswith(b"%PDF")
    markdown = (tmp_path / "Testovacia kniha.md").read_text(encoding="utf-8")
    assert "Prvá kapitola" in markdown and "**tučný**" in markdown
