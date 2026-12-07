# summarizator and e-books (.epub, issue #82): reading the title, author and
# chapters with the standard library, DRM detection, and summarizing a long
# book chapter by chapter. No test calls the real Claude - see FakeClaude.

import zipfile

import pytest

from cases.devs import summarizator
from core.configuration import user_conf
from tests.test_summarizator import REPLY, FakeClaude

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

AES_ENCRYPTION = """<?xml version="1.0"?>
<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
  <enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
  <enc:CipherData><enc:CipherReference URI="OEBPS/c1.xhtml"/></enc:CipherData></enc:EncryptedData>
</encryption>"""

FONT_ENCRYPTION = AES_ENCRYPTION.replace(
    "http://www.w3.org/2001/04/xmlenc#aes128-cbc", "http://www.idpf.org/2008/embedding"
).replace("OEBPS/c1.xhtml", "OEBPS/font.otf")


def paragraph(word, count=40):
    return " ".join([word] * count) + "."


def xhtml(heading, paragraphs):
    head = f"<h1>{heading}</h1>" if heading else ""
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">'
        f"<head><title>ignored</title></head><body>{head}{body}</body></html>"
    )


def make_epub(path, chapters, title="The Book", author="Some Author", spine=None, extra=None):
    """A minimal .epub: `chapters` is a list of (heading, paragraphs); a
    cover page comes first in the spine. `spine` reorders the chapter ids."""
    ids = [f"c{i}" for i in range(1, len(chapters) + 1)]
    manifest = '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'
    manifest += '<item id="css" href="style.css" media-type="text/css"/>'
    manifest += "".join(f'<item id="{i}" href="{i}.xhtml" media-type="application/xhtml+xml"/>' for i in ids)
    order = ["cover", *(spine or ids)]
    opf = (
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title>'
        f"<dc:creator>{author}</dc:creator></metadata>"
        f"<manifest>{manifest}</manifest>"
        f"<spine>{''.join(f'<itemref idref="{i}"/>' for i in order)}</spine></package>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/cover.xhtml", xhtml(None, ["Cover"]))
        archive.writestr("OEBPS/style.css", "p { margin: 0 }")
        for i, (heading, paragraphs) in zip(ids, chapters, strict=True):
            archive.writestr(f"OEBPS/{i}.xhtml", xhtml(heading, paragraphs))
        for name, content in (extra or {}).items():
            archive.writestr(name, content)
    return path


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude(responder=lambda prompt: ("- a point" if "Chapter mode" in prompt else REPLY, 0))
    monkeypatch.setattr(summarizator.shutil, "which", lambda name: "C:\\fake\\claude.exe")
    monkeypatch.setattr(summarizator.subprocess, "run", fake)
    return fake


@pytest.fixture
def small_limit(monkeypatch):
    """A part limit small enough that the test books count as long."""
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 1000)


def three_chapters():
    return [
        ("Introduction", [paragraph("intro"), paragraph("start")]),
        ("The First Idea", [paragraph("first"), paragraph("idea")]),
        ("Conclusion", [paragraph("end"), paragraph("bye")]),
    ]


# --- reading -------------------------------------------------------------------------


def test_title_author_and_chapters_in_spine_order(tmp_path):
    book_path = make_epub(tmp_path / "b.epub", three_chapters(), spine=["c3", "c1", "c2"])

    book = summarizator.read_epub(book_path)

    assert (book.title, book.author) == ("The Book", "Some Author")
    assert [chapter.title for chapter in book.chapters] == ["Conclusion", "Introduction", "The First Idea"]
    assert book.chapters[1].startswith("Introduction\n\nintro intro")


def test_short_items_are_not_chapters_and_a_chapter_without_heading_gets_a_number(tmp_path):
    chapters = [("Part One", []), (None, [paragraph("text")]), ("Real", [paragraph("real")])]
    book = summarizator.read_epub(make_epub(tmp_path / "b.epub", chapters))

    assert [chapter.title for chapter in book.chapters] == ["Section 1", "Real"]  # no cover, no "Part One"


@pytest.mark.parametrize(
    "extra",
    [{"META-INF/encryption.xml": AES_ENCRYPTION}, {"META-INF/rights.xml": "<rights/>"}],
    ids=["encrypted", "adobe-rights"],
)
def test_a_drm_protected_book_is_refused(tmp_path, extra):
    book_path = make_epub(tmp_path / "b.epub", three_chapters(), extra=extra)

    with pytest.raises(summarizator.SummarizatorError, match="DRM-protected"):
        summarizator.read_epub(book_path)


def test_font_obfuscation_is_not_drm(tmp_path):
    book_path = make_epub(tmp_path / "b.epub", three_chapters(), extra={"META-INF/encryption.xml": FONT_ENCRYPTION})

    assert len(summarizator.read_epub(book_path).chapters) == 3


def test_a_file_that_is_not_a_zip_is_refused(tmp_path):
    book_path = tmp_path / "b.epub"
    book_path.write_text("not a book", encoding="utf-8")

    with pytest.raises(summarizator.SummarizatorError, match="not a readable e-book"):
        summarizator.summarize_file(book_path)


def test_a_drm_book_fails_the_command_without_calling_claude(tmp_path, claude, capsys):
    book_path = make_epub(tmp_path / "b.epub", three_chapters(), extra={"META-INF/rights.xml": "<rights/>"})

    with pytest.raises(SystemExit) as stopped:
        summarizator.main([str(book_path)])

    assert stopped.value.code == 1
    assert "DRM-protected" in capsys.readouterr().out
    assert claude.calls == []


# --- summarizing ---------------------------------------------------------------------


def test_a_short_book_is_one_call(tmp_path, claude):
    book_path = make_epub(tmp_path / "b.epub", three_chapters())

    summary, saved = summarizator.summarize_file(book_path)

    assert len(claude.prompts) == 1
    assert "File type: e-book" in claude.prompts[0]
    assert "Chapter mode" not in claude.prompts[0]
    assert summary == REPLY
    assert saved.name == "b - summary.md"


def test_a_long_book_is_summarized_chapter_by_chapter_then_combined(tmp_path, claude, small_limit, capsys):
    book_path = make_epub(tmp_path / "b.epub", three_chapters())
    original = book_path.read_bytes()

    summary, saved = summarizator.summarize_file(book_path)

    chapter_prompts = [p for p in claude.prompts if "Chapter mode" in p]
    book_prompts = [p for p in claude.prompts if "Book mode" in p]
    assert len(chapter_prompts) == 3 and len(book_prompts) == 1
    assert 'Book: "The Book" by Some Author' in chapter_prompts[0]
    assert '<chapter number="2" title="The First Idea">\n- a point\n</chapter>' in book_prompts[0]

    assert summary.startswith(REPLY)
    assert "## Chapters\n\n### 1. Introduction\n\n- a point\n\n### 2. The First Idea" in summary
    assert "_Summarized chapter by chapter: 3 chapters, 5 calls._" in summary  # + language detection
    assert saved.read_text(encoding="utf-8") == summary + "\n"
    assert book_path.read_bytes() == original

    out = capsys.readouterr().out
    assert 'b.epub - "The Book" by Some Author - 3 chapters, 5 calls' in out
    assert "Chapter 3/3: Conclusion done" in out
    assert "Combining ..." in out


def test_a_long_chapter_is_split_at_paragraphs(tmp_path, claude, small_limit):
    chapters = [("Short", [paragraph("short", 50)]), ("Long", [paragraph(f"w{i}", 60) for i in range(6)])]
    book_path = make_epub(tmp_path / "b.epub", chapters)

    summary, _saved = summarizator.summarize_file(book_path)

    long_parts = [p for p in claude.prompts if '"Long" - part' in p]
    assert len(long_parts) > 1
    # The parts run in parallel, so the prompts arrive in any order.
    assert any(f"part 1 of {len(long_parts)} of this chapter" in p for p in long_parts)
    assert "### 2. Long\n\n" + "\n".join(["- a point"] * len(long_parts)) in summary


def test_the_chapters_heading_follows_the_output_language(tmp_path, claude, small_limit):
    user_conf.save_config(None, {"summarizator": {"language": "slovak"}})
    book_path = make_epub(tmp_path / "b.epub", three_chapters())

    summary, _saved = summarizator.summarize_file(book_path)

    assert "## Kapitoly" in summary
    assert claude.detection_calls == []


def test_a_book_over_the_part_limit_is_refused_before_any_call(tmp_path, claude, small_limit):
    user_conf.save_config(None, {"summarizator": {"maxParts": 2}})
    book_path = make_epub(tmp_path / "b.epub", three_chapters())

    with pytest.raises(summarizator.SummarizatorError, match="needs 3 parts, but the limit is 2"):
        summarizator.summarize_file(book_path)
    assert claude.calls == []
