#! python3
# summarizator - summarize a text document and suggest next actions, via the
# "summarizator" Claude Code agent (summarizator_agent.md, beside this file).
#
# summarizator <file>   summarize <file>, print the result, and save it
#                       beside the file as "<name> - summary.md"
# summarizator <file> <file> ...
#                       summarize several files into one combined summary,
#                       saved as "summary_yyyy_mm_dd___HH_mm_ss.md" in the
#                       (first) file's folder - see issue #85. Unsupported,
#                       missing and text-less files are skipped and listed.
# summarizator --collect <file>
#                       only for the Explorer menu wrapper: Explorer starts
#                       one process per selected file, so the first one
#                       collects the others' paths (see collect()) and makes
#                       one combined summary; the rest hand their path over
#                       and exit with HANDED_OVER_EXIT_CODE.
#
# Supported types (dispatch on extension, case-insensitive - EXTRACTORS
# below): documents, e-mails, subtitles, logs, data, tables, presentations
# and e-books (.epub). The text is
# extracted here in Python, then sent on stdin to the installed Claude Code
# CLI in headless mode:
#
#   claude -p --agents <definition> --agent summarizator --tools ""
#          --strict-mcp-config --no-session-persistence
#
# The agent definition is passed on the command line (--agents, read from
# summarizator_agent.md), so it works wherever Boring Stuff is installed -
# a git clone or `uv tool install` (issue #115). Claude runs in
# ~/.boring-stuff, not in the document's folder, so no project settings
# from there are loaded. `--tools ""` disables
# every built-in tool and `--strict-mcp-config` (with no --mcp-config)
# loads no MCP servers, so a document can't steer the agent into doing
# anything but summarizing. It uses the user's own Claude Code login - no
# API key. The document's text is sent to Anthropic.
#
# A long document is split automatically (see split_into_parts()): each
# part is summarized on its own, then one more call combines the part
# summaries. A document that would need more than summarizator.maxParts
# parts is refused before calling Claude at all.
#
# An e-book (.epub, issue #82) is summarized chapter by chapter - one call per
# chapter, a long chapter split into parts - and then the chapter summaries
# are combined into one result for the whole book (see summarize_book()).
# A short book is one call, like any other document.
#
# The original document is never modified. An existing summary is never
# overwritten ("(1)", "(2)", ... suffix, same as clipsave/move-to). See
# issue #80.
#
# Optional configuration (in ~/.boring-stuff/BoringStuff.yml) - a missing
# key falls back to the code default, without prompting:
#   summarizator:
#     language: document   # or any language name, e.g. slovak
#     maxParts: 50

import argparse
import csv
import email
import io
import json
import os
import posixpath
import re
import secrets
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from email import policy
from functools import cache, partial
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from core.batch_guard import inside_batch
from core.cloud import load_cloud_folder
from core.configuration.settings import read, setting
from core.configuration.user_conf import MissingConfigError, config_directory, create_config_path, load_config
from core.files import unique_path
from core.policy import ensure_allowed
from core.programs import find_program
from core.stats import record_usage

AGENT_NAME = "summarizator"
AGENT_FILE = Path(__file__).with_name("summarizator_agent.md")

DEFAULT_LANGUAGE = setting("summarizator.language").default
DEFAULT_MAX_PARTS = setting("summarizator.maxParts").default

# Characters of document text per Claude call - roughly 25k tokens, well
# inside the context window, leaving room for the instructions and reply.
PART_CHAR_LIMIT = 100_000

# How many part summaries run at the same time for a long document - each
# is a separate `claude -p` process (see issue #87).
PARALLEL_PARTS = 4

SUMMARY_SUFFIX = " - summary.md"

# The combined summary of several files - same timestamp style as makezip.
MULTI_SUMMARY_NAME = "summary_%Y_%m_%d___%H_%M_%S.md"


class SummarizatorError(Exception):
    """A problem to report to the user as a message + non-zero exit."""


class SkippedFile(Exception):
    """A file that can't be summarized. In a multi-file run it's skipped and
    listed with `reason`; on its own it's an error with the full message."""

    def __init__(self, reason, detail=None):
        super().__init__(detail or reason)
        self.reason = reason


# --- configuration -----------------------------------------------------------


def load_settings():
    """Return (language, max_parts). Every key has a code default; a missing
    key or section is never prompted for or written back, and an invalid
    maxParts only warns."""
    config = load_config(None)

    language = read(config, "summarizator.language") or DEFAULT_LANGUAGE
    if not isinstance(language, str):
        language = DEFAULT_LANGUAGE

    max_parts = read(config, "summarizator.maxParts")
    try:
        setting("summarizator.maxParts").validate(max_parts)
    except ValueError:
        print(
            f"Warning: summarizator.maxParts '{max_parts}' is not a positive whole number - using {DEFAULT_MAX_PARTS}."
        )
        max_parts = DEFAULT_MAX_PARTS
    return language.strip(), max_parts


def language_instruction(language):
    if language.lower() == DEFAULT_LANGUAGE:
        return "the same language as the document (the language the text inside <document> is written in)"
    return language


# --- text extraction ---------------------------------------------------------
# Each extractor returns a list of "units": the natural blocks the document
# is made of (PDF pages, paragraphs, Markdown sections). Splitting a long
# document only ever cuts between units first - see split_into_parts().

PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
MARKDOWN_HEADING = re.compile(r"^(?=#{1,6}\s)", re.MULTILINE)


def decode_text(data):
    """UTF-8 (with or without BOM), UTF-16 with a BOM, otherwise Windows
    Central European (cp1250), never failing on stray bytes. Line endings
    are normalized to \\n (Windows files use \\r\\n)."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1250", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def paragraphs(text):
    return [p.strip() for p in PARAGRAPH_BREAK.split(text) if p.strip()]


def extract_txt(path):
    return paragraphs(decode_text(path.read_bytes()))


def extract_md(path):
    text = decode_text(path.read_bytes())
    return [section.strip() for section in MARKDOWN_HEADING.split(text) if section.strip()]


def extract_pdf(path):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise SummarizatorError(f"{path.name} is password-protected - can't read its text.")
        return [(page.extract_text() or "").strip() for page in reader.pages]
    except PdfReadError as error:
        raise SummarizatorError(f"{path.name} is not a readable PDF ({error}).") from error


def extract_docx(path):
    import docx

    document = docx.Document(str(path))
    units = [p.text.strip() for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            units.append(" | ".join(cell.text.strip() for cell in row.cells))
    return [u for u in units if u]


class VisibleTextParser(HTMLParser):
    """Collects the visible text of an HTML page: <script>, <style> and the
    like are dropped, and block-level tags start a new line."""

    HIDDEN = {"script", "style", "noscript", "template", "head"}
    BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden_depth += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n\n" if tag != "br" else "\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden_depth = max(0, self.hidden_depth - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)

    def text(self):
        joined = "".join(self.parts)
        lines = [" ".join(line.split()) for line in joined.splitlines()]
        return "\n".join(lines)


def html_to_text(html):
    parser = VisibleTextParser()
    parser.feed(html)
    parser.close()
    return parser.text()


def extract_html(path):
    return paragraphs(html_to_text(decode_text(path.read_bytes())))


def extract_rtf(path):
    from striprtf.striprtf import rtf_to_text

    return paragraphs(rtf_to_text(decode_text(path.read_bytes()), errors="ignore"))


def email_units(headers, plain_body, html_body):
    """Context headers first (as one unit), then the body's paragraphs - the
    plain-text body, or the HTML body converted to text if there's none."""
    header_lines = [f"{name}: {value}" for name, value in headers if value]
    body = plain_body if plain_body and plain_body.strip() else html_to_text(html_body or "")
    body_units = paragraphs(body)
    if not body_units:
        return []  # headers alone are no content to summarize
    return ["\n".join(header_lines), *body_units] if header_lines else body_units


def extract_msg(path):
    import extract_msg as msg_lib

    msg = msg_lib.Message(str(path))
    try:
        html = msg.htmlBody
        if isinstance(html, bytes):
            html = decode_text(html)
        headers = [
            ("From", msg.sender),
            ("To", msg.to),
            ("Cc", msg.cc),
            ("Date", str(msg.date) if msg.date else None),
            ("Subject", msg.subject),
        ]
        return email_units(headers, msg.body, html)
    finally:
        msg.close()


def extract_eml(path):
    with open(path, "rb") as f:
        message = email.message_from_binary_file(f, policy=policy.default)
    headers = [(name, message.get(name)) for name in ("From", "To", "Cc", "Date", "Subject")]
    plain = message.get_body(preferencelist=("plain",))
    html = message.get_body(preferencelist=("html",))
    return email_units(
        headers,
        plain.get_content() if plain is not None else None,
        html.get_content() if html is not None else None,
    )


# --- more file types (issue #81) ----------------------------------------------

SUBTITLE_TIMING = re.compile(r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->")
SUBTITLE_TAG = re.compile(r"<[^>]+>")


def extract_subtitles(path):
    """One unit per cue - only the spoken lines: cue numbers, timestamps,
    the WEBVTT header and NOTE/STYLE blocks are dropped."""
    units = []
    for block in PARAGRAPH_BREAK.split(decode_text(path.read_bytes())):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        timing = next((i for i, line in enumerate(lines) if SUBTITLE_TIMING.match(line)), None)
        if timing is None:
            continue
        spoken = " ".join(SUBTITLE_TAG.sub("", line) for line in lines[timing + 1 :]).strip()
        if spoken:
            units.append(Unit(spoken, joiner="\n"))
    return units


def extract_lines(path):
    """Logs and JSON/XML/YAML: one unit per line, so a large file is only
    ever split between lines."""
    return [Unit(line, joiner="\n") for line in decode_text(path.read_bytes()).split("\n") if line.strip()]


def format_row(values):
    return " | ".join("" if value is None else str(value).strip() for value in values)


def extract_csv(path):
    """The header row is attached to every data row as its Unit header, so
    it's repeated at the top of every part of a large file."""
    text = decode_text(path.read_bytes())
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = format_row(rows[0])
    if len(rows) == 1:
        return [header]
    return [Unit(format_row(row), header=header, joiner="\n") for row in rows[1:]]


def extract_xlsx(path):
    """Every sheet: "Sheet: <name>" plus its first row is the header of each
    of the sheet's rows, so a sheet split across parts keeps both. Only cell
    values are read (formulas as their last computed value)."""
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        units = []
        for sheet in workbook.worksheets:
            rows = [format_row(row) for row in sheet.iter_rows(values_only=True)]
            rows = [row for row in rows if row.replace("|", "").strip()]
            if not rows:
                continue
            header = f"Sheet: {sheet.title}\n{rows[0]}"
            if len(rows) == 1:
                units.append(header)
            units.extend(Unit(row, header=header, joiner="\n") for row in rows[1:])
        return units
    finally:
        workbook.close()


ODF_TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"


def extract_odt(path):
    """An .odt is a zip; its text lives in content.xml as text:h / text:p
    elements - read with the standard library only."""
    import xml.etree.ElementTree as ElementTree
    import zipfile

    try:
        with zipfile.ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("content.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as error:
        raise SummarizatorError(f"{path.name} is not a readable OpenDocument text file ({error}).") from error
    units = []
    for element in root.iter():
        if element.tag in (f"{{{ODF_TEXT_NS}}}h", f"{{{ODF_TEXT_NS}}}p"):
            text = " ".join("".join(element.itertext()).split())
            if text:
                units.append(text)
    return units


def extract_pptx(path):
    """One unit per slide, in order: the slide's text, then its speaker
    notes."""
    import pptx

    presentation = pptx.Presentation(str(path))
    units = []
    for number, slide in enumerate(presentation.slides, start=1):
        texts = [shape.text_frame.text.strip() for shape in slide.shapes if shape.has_text_frame]
        for shape in slide.shapes:
            if shape.has_table:
                texts.extend(format_row(cell.text for cell in row.cells) for row in shape.table.rows)
        lines = [text for text in texts if text]
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"Speaker notes: {notes}")
        if lines:
            units.append(f"Slide {number}:\n" + "\n".join(lines))
    return units


# --- e-books (.epub, issue #82) ------------------------------------------------
# An .epub is a zip of XHTML files. META-INF/container.xml names the package
# (.opf) file, whose metadata has the title and author and whose spine lists
# the documents in reading order - each spine item is one chapter. Standard
# library only.

CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
XMLENC_NS = "http://www.w3.org/2001/04/xmlenc#"
# Font obfuscation also uses META-INF/encryption.xml, but only hides fonts -
# such a book is not DRM-protected.
FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
HTML_TYPES = {"application/xhtml+xml", "text/html"}
# A spine item with less text than this (a cover page, a "Part One"
# separator, an empty page) is not a chapter.
MIN_CHAPTER_CHARS = 200
CHAPTER_HEADING = re.compile(r"<h([1-3])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)


class Chapter(str):
    """A chapter's text, with its title."""

    def __new__(cls, text, title):
        chapter = super().__new__(cls, text)
        chapter.title = title
        return chapter


@dataclass
class Book:
    title: str
    author: str
    chapters: list


def epub_is_protected(archive):
    """True for a DRM-protected book: Adobe's rights.xml, or an
    encryption.xml that encrypts anything with more than font obfuscation."""
    names = set(archive.namelist())
    if "META-INF/rights.xml" in names:
        return True
    if "META-INF/encryption.xml" not in names:
        return False
    try:
        root = ElementTree.fromstring(archive.read("META-INF/encryption.xml"))
    except ElementTree.ParseError:
        return True
    methods = [method.get("Algorithm") for method in root.iter(f"{{{XMLENC_NS}}}EncryptionMethod")]
    return not methods or any(method not in FONT_OBFUSCATION for method in methods)


def chapter_title(html, number):
    match = CHAPTER_HEADING.search(html)
    if match:
        title = " ".join(html_to_text(match.group(2)).split())
        if title:
            return title
    return f"Section {number}"


def read_epub(path):
    """The book's title, author and chapters in reading order."""
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as error:
        raise SummarizatorError(f"{path.name} is not a readable e-book (not a zip archive).") from error
    with archive:
        if epub_is_protected(archive):
            raise SummarizatorError(
                f"{path.name} is DRM-protected - its text can't be read. Only e-books without DRM can be summarized."
            )
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        rootfile = container.find(f".//{{{CONTAINER_NS}}}rootfile").get("full-path")
        package = ElementTree.fromstring(archive.read(rootfile))
        base = posixpath.dirname(rootfile)

        title = (package.findtext(f".//{{{DC_NS}}}title") or path.stem).strip()
        author = (package.findtext(f".//{{{DC_NS}}}creator") or "").strip()
        manifest = {
            item.get("id"): (item.get("href"), item.get("media-type")) for item in package.iter(f"{{{OPF_NS}}}item")
        }

        chapters = []
        for itemref in package.iter(f"{{{OPF_NS}}}itemref"):
            href, media_type = manifest.get(itemref.get("idref"), (None, None))
            if href is None or media_type not in HTML_TYPES:
                continue
            name = posixpath.normpath(posixpath.join(base, unquote(href.split("#")[0])))
            html = decode_text(archive.read(name))
            text = "\n\n".join(paragraphs(html_to_text(html)))
            if len(text) < MIN_CHAPTER_CHARS:
                continue
            chapters.append(Chapter(text, chapter_title(html, len(chapters) + 1)))
    return Book(title, author, chapters)


def extract_epub(path):
    return read_epub(path).chapters


EXTRACTORS = {
    ".txt": extract_txt,
    ".md": extract_md,
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".msg": extract_msg,
    ".eml": extract_eml,
    ".html": extract_html,
    ".htm": extract_html,
    ".rtf": extract_rtf,
    ".srt": extract_subtitles,
    ".vtt": extract_subtitles,
    ".log": extract_lines,
    ".csv": extract_csv,
    ".json": extract_lines,
    ".xml": extract_lines,
    ".yaml": extract_lines,
    ".yml": extract_lines,
    ".xlsx": extract_xlsx,
    ".odt": extract_odt,
    ".pptx": extract_pptx,
    ".epub": extract_epub,
}

# What kind of file the agent is reading - told to it in the prompt, since
# a log or a spreadsheet isn't summarized like prose (see "File kinds" in
# summarizator_agent.md).
FILE_KINDS = {
    ".txt": "text",
    ".md": "text",
    ".pdf": "document",
    ".docx": "document",
    ".odt": "document",
    ".rtf": "document",
    ".html": "web page",
    ".htm": "web page",
    ".msg": "e-mail",
    ".eml": "e-mail",
    ".srt": "subtitles",
    ".vtt": "subtitles",
    ".log": "log",
    ".csv": "data table (CSV)",
    ".xlsx": "spreadsheet",
    ".json": "structured data (JSON)",
    ".xml": "structured data (XML)",
    ".yaml": "structured data (YAML)",
    ".yml": "structured data (YAML)",
    ".pptx": "presentation",
    ".epub": "e-book",
}


# How the console names the extracted units, e.g. "247 pages".
BLOCK_NAMES = {
    ".pdf": "pages",
    ".pptx": "slides",
    ".epub": "chapters",
    ".srt": "subtitle cues",
    ".vtt": "subtitle cues",
    ".csv": "rows",
    ".xlsx": "rows",
    **{ext: "lines" for ext in (".log", ".json", ".xml", ".yaml", ".yml")},
}


def file_kind(file_name):
    return FILE_KINDS.get(Path(file_name).suffix.lower(), "text")


def extract_units(path):
    extractor = EXTRACTORS.get(path.suffix.lower())
    if extractor is None:
        supported = ", ".join(sorted(EXTRACTORS))
        raise SummarizatorError(f"Unsupported file type '{path.suffix}' - summarizator supports: {supported}")
    return [unit for unit in extractor(path) if unit.strip()]


# --- splitting (generic: reused by other file types, see #81 / #82) ----------


def split_paragraphs(text):
    return paragraphs(text)


def split_lines(text):
    return [line for line in text.splitlines() if line.strip()]


def split_hard(text, limit):
    """Last resort for a single line longer than `limit`: cut after a
    sentence end, or else at a space, as close to the limit as possible."""
    pieces = []
    while len(text) > limit:
        window = text[:limit]
        cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
        if cut <= 0:
            cut = window.rfind(" ")
        cut = cut + 1 if cut > 0 else limit
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        pieces.append(text)
    return pieces


FALLBACK_SPLITTERS = [split_paragraphs, split_lines]


class Unit(str):
    """A unit of text that carries packing hints for split_into_parts():
    `joiner` goes between it and the unit before it ("\\n" for lines and
    rows, the default "\\n\\n" for paragraphs and pages), and `header` -
    e.g. a CSV header row or "Sheet: <name>" plus its header row - is put at
    the top of every part the unit lands in, so each part still makes sense
    on its own (issue #81). A plain str is a unit with no header and the
    default joiner."""

    def __new__(cls, text, header=None, joiner="\n\n"):
        unit = super().__new__(cls, text)
        unit.header = header
        unit.joiner = joiner
        return unit


def unit_hints(unit):
    return getattr(unit, "header", None), getattr(unit, "joiner", "\n\n")


def break_down(unit, limit, fallbacks=None):
    """Split one oversized unit with the next finer splitter (paragraphs,
    then lines, then a hard cut at a sentence end) until every piece fits."""
    if len(unit) <= limit:
        return [unit]
    fallbacks = FALLBACK_SPLITTERS if fallbacks is None else fallbacks
    for i, splitter in enumerate(fallbacks):
        pieces = splitter(unit)
        if len(pieces) > 1:
            result = []
            for piece in pieces:
                result.extend(break_down(piece, limit, fallbacks[i + 1 :]))
            return result
    return split_hard(unit, limit)


def split_into_parts(units, limit=PART_CHAR_LIMIT):
    """Pack consecutive units into as few parts as possible, each at most
    `limit` characters, never cutting inside a unit unless the unit alone is
    over the limit (then it's broken down - see break_down()). Units with a
    header get it repeated at the top of every part they land in (see
    Unit)."""
    pieces = []
    for unit in units:
        header, joiner = unit_hints(unit)
        room = limit - (len(header) + 1 if header else 0)
        for piece in break_down(unit, max(room, 1)):
            pieces.append(Unit(piece, header, joiner) if header or joiner != "\n\n" else piece)

    parts, current, current_len, current_header = [], [], 0, None

    def additions(piece, header, joiner):
        if not current:
            return [header, "\n", piece] if header else [piece]
        if header and header != current_header:
            return ["\n\n", header, "\n", piece]
        return [joiner, piece]

    for piece in pieces:
        header, joiner = unit_hints(piece)
        added = additions(piece, header, joiner)
        added_len = sum(map(len, added))
        if current and current_len + added_len > limit:
            parts.append("".join(current))
            current, current_len, current_header = [], 0, None
            added = additions(piece, header, joiner)
            added_len = sum(map(len, added))
        current.extend(added)
        current_len += added_len
        if header:
            current_header = header
    if current:
        parts.append("".join(current))
    return parts


# --- calling Claude ----------------------------------------------------------


def find_claude():
    executable = find_program("claude")
    if executable is None:
        raise SummarizatorError(
            "The Claude Code CLI ('claude') was not found on PATH - install it and sign in, then try again."
        )
    return executable


@cache
def agent_definition():
    """The --agents JSON for the summarizator agent: AGENT_FILE's front
    matter gives the description, the rest is the agent's prompt."""
    text = AGENT_FILE.read_text(encoding="utf-8")
    _before, front_matter, prompt = text.split("---\n", 2)
    fields = dict(line.split(":", 1) for line in front_matter.splitlines() if ":" in line)
    agent = {"description": fields["description"].strip(), "prompt": prompt.strip(), "tools": []}
    return json.dumps({AGENT_NAME: agent})


def claude_folder():
    """Where Claude runs: Boring Stuff's own settings folder, so neither the
    document's folder nor the install folder adds its project settings."""
    folder = config_directory()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def run_claude(executable, prompt):
    """One headless call to the summarizator agent; returns its reply."""
    result = subprocess.run(
        [
            executable,
            "-p",
            "--agents",
            agent_definition(),
            "--agent",
            AGENT_NAME,
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ],
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=claude_folder(),
    )
    reply = (result.stdout or "").strip()
    if result.returncode != 0 or not reply:
        details = reply or (result.stderr or "").strip() or f"exit code {result.returncode}"
        raise SummarizatorError(f"The Claude call failed: {details}")
    return reply


def document_prompt(file_name, language, text, part=None, total=None, size=None):
    lines = [
        f"Document: {file_name}",
        f"File type: {file_kind(file_name)}",
        *([f"Size of the whole file: {size}"] if size else []),
        f"Output language: {language_instruction(language)}",
    ]
    if part is None:
        lines.append("Summarize the whole document and propose next actions.")
    else:
        lines.append(
            f"Part mode: this is part {part} of {total} of a larger document - a fragment, "
            "not the whole thing. Summarize this part and the actions it implies."
        )
    return "\n".join(lines) + f"\n\n<document>\n{text}\n</document>\n" + language_reminder(language)


def language_reminder(language):
    """Repeated after the document: with a long document the instruction at
    the top gets lost, and a real 100k-character English book came back
    summarized in Slovak until this was added (see issue #87)."""
    return f"\nReminder - output language: {language_instruction(language)}.\n"


def combine_prompt(file_name, language, part_summaries, size=None):
    blocks = "\n\n".join(
        f'<part number="{i}">\n{summary}\n</part>' for i, summary in enumerate(part_summaries, start=1)
    )
    size_line = f"Size of the whole file: {size}\n" if size else ""
    return (
        f"Document: {file_name}\n"
        f"File type: {file_kind(file_name)}\n"
        f"{size_line}"
        f"Output language: {language_instruction(language)}\n"
        f"Combine mode: the document was summarized in {len(part_summaries)} parts. Merge the part "
        "summaries below into one Summary / Next actions result for the whole document.\n\n"
        f"<document>\n{blocks}\n</document>\n" + language_reminder(language)
    )


LANGUAGE_SAMPLE_CHARS = 3000
# The whole reply must be one word - Markdown and punctuation around it are
# ignored ("**English**.") - or it is no language name at all (issue #156).
LANGUAGE_NAME = re.compile(r"[\W_]*([A-Za-z]+)[\W_]*")


def detect_language(executable, text):
    """The document's language as an English name (e.g. "English"), from a
    short sample - or None if the reply isn't a plausible language name.

    Asked separately because "the same language as the document" was not
    reliable: a real English book came back summarized in Slovak, while an
    explicit "English" was always honoured (see issue #87)."""
    sample = text[:LANGUAGE_SAMPLE_CHARS]
    reply = run_claude(
        executable,
        "Language detection only - do not summarize. In which natural language is the text inside "
        "<document> written? Answer with just its English name, one word (e.g. English, Slovak).\n\n"
        f"<document>\n{sample}\n</document>\n",
    )
    match = LANGUAGE_NAME.fullmatch(reply)
    if match is None or len(match.group(1)) > 20:
        return None
    return match.group(1).capitalize()


def elapsed(start):
    return f"{time.monotonic() - start:.0f} s"


def run_in_parallel(tasks):
    """Run `tasks` - (label, function) pairs - up to PARALLEL_PARTS at a time
    (each is a separate `claude -p` process), print "<label> done (<time>)"
    as each finishes, and return the results in task order. The first
    failure is re-raised."""
    results = [None] * len(tasks)
    if not tasks:
        return results

    def timed(function):
        start = time.monotonic()
        return function(), elapsed(start)

    executor = ThreadPoolExecutor(max_workers=min(PARALLEL_PARTS, len(tasks)))
    try:
        futures = {executor.submit(timed, function): (i, label) for i, (label, function) in enumerate(tasks)}
        for future in as_completed(futures):
            index, label = futures[future]
            results[index], took = future.result()  # re-raises a failed task's error
            print(f"{label} done ({took})")
    finally:
        # On a failure, don't start the tasks still waiting; the ones
        # already running are left to finish.
        executor.shutdown(wait=True, cancel_futures=True)
    return results


def summarize_parts(executable, file_name, language, parts, size=None):
    """Summarize `parts` (the output of split_into_parts()): one call for a
    single part, otherwise one call per part - up to PARALLEL_PARTS at a
    time, since parts are independent - plus a combining call that gets
    the part summaries in part order (see issue #87)."""
    if len(parts) == 1:
        print("Summarizing ...")
        start = time.monotonic()
        summary = run_claude(executable, document_prompt(file_name, language, parts[0], size=size))
        print(f"Done ({elapsed(start)})")
        return summary

    total = len(parts)
    workers = min(PARALLEL_PARTS, total)
    print(f"{file_name} - long document, split into {total} parts, summarizing up to {workers} at a time")
    summaries = run_in_parallel(
        [
            (
                f"Part {number}/{total}",
                partial(run_claude, executable, document_prompt(file_name, language, text, number, total, size)),
            )
            for number, text in enumerate(parts, start=1)
        ]
    )

    print("Combining ...")
    start = time.monotonic()
    combined = run_claude(executable, combine_prompt(file_name, language, summaries, size))
    print(f"Combined ({elapsed(start)})")
    return combined


# --- reading files -----------------------------------------------------------


@dataclass
class Document:
    path: Path
    units: list
    size: str  # e.g. "247 pages, 512,345 characters" - also told to the agent
    book: Book = None  # title and author of an .epub


def read_document(path):
    """Extract `path`'s text. Raises SkippedFile when it can't be
    summarized: missing, not a file, an unsupported type, unreadable, or no
    extractable text."""
    if not path.is_file():
        reason = "file not found" if not path.exists() else "not a file"
        raise SkippedFile(reason, f"'{path}' is not a file.")
    if path.suffix.lower() not in EXTRACTORS:
        supported = ", ".join(sorted(EXTRACTORS))
        raise SkippedFile(
            "unsupported file type",
            f"Unsupported file type '{path.suffix}' - summarizator supports: {supported}",
        )

    start = time.monotonic()
    print(f"Reading {path.name} ...")
    book = None
    try:
        if path.suffix.lower() == ".epub":
            book = read_epub(path)
            units = book.chapters
        else:
            units = extract_units(path)
    except SummarizatorError as error:
        raise SkippedFile(str(error)) from error
    except Exception as error:  # a damaged file of a supported type
        message = f"{path.name} can't be read ({type(error).__name__}: {error})."
        raise SkippedFile(message) from error
    block_name = BLOCK_NAMES.get(path.suffix.lower(), "text blocks")
    # Also told to the agent: a part only sees its own slice, so it can't
    # know e.g. how many rows the whole CSV has.
    size = f"{len(units)} {block_name}, {sum(map(len, units)):,} characters"
    print(f"{size} ({elapsed(start)})")
    if not units:
        raise SkippedFile(
            "no extractable text",
            f"{path.name} has no extractable text (a scanned PDF without a text layer, or an empty file?).",
        )
    return Document(path, units, size, book)


def select_documents(paths):
    """Read every path; return (documents, skipped) - the documents sorted
    by file name, so the result doesn't depend on the order Explorer hands
    the files over in, and skipped as (path, SkippedFile) pairs. A file given
    twice is read once."""
    documents, skipped, seen = [], [], set()
    for path in paths:
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            documents.append(read_document(path))
        except SkippedFile as skip:
            skipped.append((path, skip))
    documents.sort(key=lambda document: (document.path.name.lower(), str(document.path).lower()))
    return documents, skipped


def plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


def print_selection(documents, skipped):
    print()
    print(f"Analyzing {plural(len(documents), 'file')}:")
    for document in documents:
        print(f"  {document.path.name}")
    if skipped:
        print(f"Skipped {plural(len(skipped), 'file')}:")
        width = max(len(path.name) for path, _skip in skipped)
        for path, skip in skipped:
            print(f"  {path.name:<{width}}  - {skip.reason}")
    print()


# --- summarizing -------------------------------------------------------------


def summary_path_for(path):
    return unique_path(path.with_name(f"{path.stem}{SUMMARY_SUFFIX}"))


def check_part_limit(count, max_parts, what):
    if count > max_parts:
        raise SummarizatorError(
            f"{what} needs {count} parts, but the limit is {max_parts}.\n"
            f"Raise summarizator.maxParts in {create_config_path(None)} to summarize it anyway."
        )


def resolve_language(executable, language, sample):
    if language.lower() == DEFAULT_LANGUAGE:
        detected = detect_language(executable, sample)
        if detected:
            print(f"Language: {detected}")
            return detected
    return language


def summarize_document(document, start=None):
    """Summarize one document, save the result beside it as
    "<name> - summary.md" and return (summary_text, saved_path)."""
    start = time.monotonic() if start is None else start
    path = document.path
    language, max_parts = load_settings()
    parts = split_into_parts(document.units, limit=PART_CHAR_LIMIT)
    if document.book is not None and len(parts) > 1:
        return summarize_book(document, language, max_parts, start)
    check_part_limit(len(parts), max_parts, path.name)

    executable = find_claude()
    language = resolve_language(executable, language, parts[0])
    summary = summarize_parts(executable, path.name, language, parts, document.size)
    if len(parts) > 1:
        summary += f"\n\n_Summarized in {len(parts)} parts._"

    target = summary_path_for(path)
    target.write_text(summary + "\n", encoding="utf-8")
    print(f"Total time: {elapsed(start)}")
    return summary, target


# --- e-books: chapter by chapter (issue #82) -----------------------------------

CHAPTERS_HEADING = {"slovak": "Kapitoly", "czech": "Kapitoly", "german": "Kapitel"}


def book_label(book):
    return f'"{book.title}"' + (f" by {book.author}" if book.author else "")


def book_lines(file_name, book, language):
    return [
        f"Document: {file_name}",
        f"File type: {file_kind(file_name)}",
        f"Book: {book_label(book)}",
        f"Output language: {language_instruction(language)}",
    ]


def chapter_prompt(file_name, book, language, number, total, chapter, text, part=None, parts=None):
    where = f'chapter {number} of {total}, "{chapter.title}"'
    if part is not None:
        where += f" - part {part} of {parts} of this chapter"
    lines = [
        *book_lines(file_name, book, language),
        f"Chapter mode: this is {where}. Summarize just this text as 3-8 short bullet points - "
        "no headings, no next actions.",
    ]
    return "\n".join(lines) + f"\n\n<document>\n{text}\n</document>\n" + language_reminder(language)


def book_prompt(file_name, book, language, chapters, chapter_summaries):
    blocks = "\n\n".join(
        f'<chapter number="{number}" title="{chapter.title}">\n{summary}\n</chapter>'
        for number, (chapter, summary) in enumerate(zip(chapters, chapter_summaries, strict=True), start=1)
    )
    lines = [
        *book_lines(file_name, book, language),
        f"Book mode: the book was summarized chapter by chapter. Below are the summaries of its "
        f"{len(chapters)} chapters in reading order. Write one Summary / Next actions result for the whole book.",
    ]
    return "\n".join(lines) + f"\n\n<document>\n{blocks}\n</document>\n" + language_reminder(language)


def summarize_book(document, language, max_parts, start):
    """A book too long for one call: every chapter is summarized on its own
    (a chapter over the limit is split at paragraphs and its part summaries
    joined), up to PARALLEL_PARTS at a time; then the chapter summaries are
    combined into the book's Summary / Next actions. The saved file adds the
    chapter summaries. The parts - chapters plus the extra parts of split
    chapters - are checked against summarizator.maxParts before any call."""
    path, book = document.path, document.book
    chapter_parts = [split_into_parts([chapter], limit=PART_CHAR_LIMIT) for chapter in book.chapters]
    part_count = sum(map(len, chapter_parts))
    check_part_limit(part_count, max_parts, path.name)

    executable = find_claude()
    detecting = language.lower() == DEFAULT_LANGUAGE
    calls = part_count + 1 + (1 if detecting else 0)
    total = len(book.chapters)
    print(f"{path.name} - {book_label(book)} - {plural(total, 'chapter')}, {plural(calls, 'call')}")
    language = resolve_language(executable, language, chapter_parts[0][0])
    print(f"Summarizing up to {PARALLEL_PARTS} chapters at a time ...")

    tasks, owners = [], []
    for number, (chapter, parts) in enumerate(zip(book.chapters, chapter_parts, strict=True), start=1):
        for part, text in enumerate(parts, start=1):
            label = f"Chapter {number}/{total}: {chapter.title}"
            if len(parts) == 1:
                prompt = chapter_prompt(path.name, book, language, number, total, chapter, text)
            else:
                label += f", part {part}/{len(parts)}"
                prompt = chapter_prompt(path.name, book, language, number, total, chapter, text, part, len(parts))
            tasks.append((label, partial(run_claude, executable, prompt)))
            owners.append(number - 1)
    per_chapter = [[] for _ in book.chapters]
    for owner, summary in zip(owners, run_in_parallel(tasks), strict=True):
        per_chapter[owner].append(summary)
    chapter_summaries = ["\n".join(summaries) for summaries in per_chapter]

    print("Combining ...")
    combine_start = time.monotonic()
    summary = run_claude(executable, book_prompt(path.name, book, language, book.chapters, chapter_summaries))
    print(f"Combined ({elapsed(combine_start)})")

    heading = CHAPTERS_HEADING.get(language.lower(), "Chapters")
    chapters_section = "\n\n".join(
        f"### {number}. {chapter.title}\n\n{chapter_summary}"
        for number, (chapter, chapter_summary) in enumerate(zip(book.chapters, chapter_summaries, strict=True), 1)
    )
    summary += (
        f"\n\n## {heading}\n\n{chapters_section}\n\n"
        f"_Summarized chapter by chapter: {plural(total, 'chapter')}, {plural(calls, 'call')}._"
    )
    target = summary_path_for(path)
    target.write_text(summary + "\n", encoding="utf-8")
    print(f"Total time: {elapsed(start)}")
    return summary, target


def summarize_file(path):
    """Summarize `path`, save the result beside it and return
    (summary_text, saved_path). Raises SummarizatorError for anything the
    user should be told about; writes nothing in that case."""
    start = time.monotonic()
    try:
        document = read_document(path)
    except SkippedFile as skip:
        raise SummarizatorError(str(skip)) from skip
    return summarize_document(document, start)


def document_labels(documents):
    """How the files are named in the combined summary: file names, or full
    paths when they come from different folders."""
    if len({document.path.resolve().parent for document in documents}) == 1:
        return [document.path.name for document in documents]
    return [str(document.path.resolve()) for document in documents]


def files_prompt(language, labels, documents, file_summaries):
    blocks = "\n\n".join(
        f'<file name="{label}" type="{file_kind(document.path.name)}" size="{document.size}">\n{summary}\n</file>'
        for label, document, summary in zip(labels, documents, file_summaries, strict=True)
    )
    listing = "\n".join(f"- {label}" for label in labels)
    return (
        f"Files mode: {len(labels)} separate files that belong together were each summarized. "
        "Combine their summaries below into one result covering all of them, in the four-section "
        "files-mode format.\n"
        f"Output language: {language_instruction(language)}\n"
        f"The analyzed files, in this order (list them exactly like this):\n{listing}\n\n"
        f"<document>\n{blocks}\n</document>\n" + language_reminder(language)
    )


def summarize_each(executable, documents, language, parts_per_document):
    """The summary of every document, in order. All parts of all files run
    through one pool (up to PARALLEL_PARTS at a time); then the parts of
    each split file are combined."""
    count = len(documents)
    for number, (document, parts) in enumerate(zip(documents, parts_per_document, strict=True), start=1):
        note = f" - long document, split into {len(parts)} parts" if len(parts) > 1 else ""
        print(f"File {number}/{count}: {document.path.name}{note}")
    print(f"Summarizing up to {PARALLEL_PARTS} at a time ...")

    tasks, owners = [], []
    for number, (document, parts) in enumerate(zip(documents, parts_per_document, strict=True), start=1):
        name, total = document.path.name, len(parts)
        for part, text in enumerate(parts, start=1):
            if total == 1:
                label = f"File {number}/{count} {name}"
                prompt = document_prompt(name, language, text, size=document.size)
            else:
                label = f"File {number}/{count} {name}, part {part}/{total}"
                prompt = document_prompt(name, language, text, part, total, document.size)
            tasks.append((label, partial(run_claude, executable, prompt)))
            owners.append(number - 1)
    results = run_in_parallel(tasks)

    per_document = [[] for _ in documents]
    for owner, summary in zip(owners, results, strict=True):
        per_document[owner].append(summary)

    combine_tasks, combine_owners = [], []
    for index, (document, summaries) in enumerate(zip(documents, per_document, strict=True)):
        if len(summaries) > 1:
            prompt = combine_prompt(document.path.name, language, summaries, document.size)
            combine_tasks.append((f"{document.path.name}: parts combined", partial(run_claude, executable, prompt)))
            combine_owners.append(index)
    file_summaries = [summaries[0] for summaries in per_document]
    for index, summary in zip(combine_owners, run_in_parallel(combine_tasks), strict=True):
        file_summaries[index] = summary
    return file_summaries


def multi_summary_path(documents, now=None):
    now = datetime.now() if now is None else now
    return unique_path(documents[0].path.resolve().parent / now.strftime(MULTI_SUMMARY_NAME))


def summarize_documents(documents, start=None):
    """Summarize several documents into one combined summary, saved in the
    first document's folder as summary_<timestamp>.md; return
    (summary_text, saved_path). The total number of parts across all files
    is checked against summarizator.maxParts before any call to Claude."""
    start = time.monotonic() if start is None else start
    language, max_parts = load_settings()
    parts_per_document = [split_into_parts(document.units, limit=PART_CHAR_LIMIT) for document in documents]
    check_part_limit(sum(map(len, parts_per_document)), max_parts, f"Summarizing these {len(documents)} files")

    executable = find_claude()
    sample_size = max(LANGUAGE_SAMPLE_CHARS // len(documents), 200)
    sample = "\n\n".join(parts[0][:sample_size] for parts in parts_per_document)
    language = resolve_language(executable, language, sample)

    file_summaries = summarize_each(executable, documents, language, parts_per_document)
    labels = document_labels(documents)
    print("Combining all files ...")
    combine_start = time.monotonic()
    summary = run_claude(executable, files_prompt(language, labels, documents, file_summaries))
    print(f"Combined ({elapsed(combine_start)})")

    target = multi_summary_path(documents)
    target.write_text(summary + "\n", encoding="utf-8")
    print(f"Total time: {elapsed(start)}")
    return summary, target


def summarize_paths(paths):
    """The command: one path behaves exactly like the single-file command
    (#80); several paths are read, the unusable ones skipped and listed, and
    what's left is summarized together - or on its own, if only one file is
    left (issue #85)."""
    start = time.monotonic()
    if len(paths) == 1:
        return summarize_file(paths[0])

    documents, skipped = select_documents(paths)
    print_selection(documents, skipped)
    if not documents:
        raise SummarizatorError("Nothing to analyze - none of the given files can be summarized.")
    if len(documents) == 1:
        return summarize_document(documents[0], start)
    return summarize_documents(documents, start)


def parse_paths(arguments):
    """Each argument is a path - but if all of them joined with spaces name
    an existing file, that's the one path (an unquoted path with spaces,
    as the single-file command always accepted)."""
    if len(arguments) > 1:
        joined = Path(" ".join(arguments))
        if joined.is_file():
            return [joined]
    return [Path(argument) for argument in arguments]


def queued_run_refusal(paths):
    """In a batch queue run, the reason these paths can't be summarized, or
    None. The queue file is in the cloud folder, so whoever writes it may
    only have files read that are already in the cloud folder - never a
    local document, and never one whose summary would land in the cloud
    folder next to the first path."""
    try:
        cloud_folder = load_cloud_folder().resolve()
    except (MissingConfigError, OSError) as error:
        return f"Not summarized: the cloud folder is not set up ({error})."
    for path in paths:
        if not path.is_absolute():
            return f"Not summarized: {path} is not a full path - a queued run reads only files in {cloud_folder}."
        try:
            inside = path.resolve().is_relative_to(cloud_folder)
        except OSError:
            inside = False
        if not inside:
            return f"Not summarized: {path} is outside {cloud_folder} - a queued run reads only files there."
    return None


# --- collecting an Explorer multi-selection (--collect) ----------------------
# Explorer starts the menu command once per selected file. The first
# process to start takes a lock and becomes the collector; every other one
# writes its path into the spool folder (one file per path, so no two
# writers share a file) and exits with HANDED_OVER_EXIT_CODE, which the
# wrapper .bat recognizes to close its console at once. The collector
# stops when no path has arrived for QUIET_WINDOW seconds, releases the
# lock and summarizes everything it got - a later selection starts a new
# collector.

QUIET_WINDOW = 1.0
POLL_INTERVAL = 0.1
STALE_LOCK_SECONDS = 300
HANDED_OVER_EXIT_CODE = 3
LOCK_NAME = "summarizator-collect.lock"
SPOOL_NAME = "summarizator-spool"


def state_dir():
    return Path.home() / ".boring-stuff"


def process_alive(pid):
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process_query_limited_information, still_active, access_denied = 0x1000, 259, 5
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return ctypes.get_last_error() == access_denied
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_lock(lock_path):
    """(content, age_seconds) of the lock, or None if there is none."""
    try:
        content = lock_path.read_text(encoding="utf-8")
        age = time.time() - lock_path.stat().st_mtime
    except OSError:
        return None
    return content, age


def lock_is_stale(content, age):
    """A lock left behind by a crashed collector: too old, or its process is
    gone. A lock still being written (no pid yet) is not stale."""
    if age > STALE_LOCK_SECONDS:
        return True
    try:
        pid = int(content.split()[0])
    except (ValueError, IndexError):
        return False
    return not process_alive(pid)


def try_lock(lock_path):
    """Take the collector lock (atomic exclusive create); a stale lock is
    taken over. True if this process now holds it."""
    for _attempt in range(3):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            state = read_lock(lock_path)
            if state is None:
                continue  # released meanwhile - try again
            content, age = state
            if not lock_is_stale(content, age):
                return False
            # Move the stale lock aside - only one racing process can - and
            # put it back if it turns out someone had just replaced it.
            moved = lock_path.with_name(f"{lock_path.name}.{os.getpid()}-{secrets.token_hex(4)}")
            try:
                os.rename(lock_path, moved)
            except OSError:
                continue
            if moved.read_text(encoding="utf-8") != content:
                try:
                    os.rename(moved, lock_path)
                except OSError:
                    moved.unlink(missing_ok=True)
                return False
            moved.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as lock_file:
            lock_file.write(f"{os.getpid()} {time.time()}")
        return True
    return False


def hand_over(path, spool):
    """Write `path` into the spool as its own file (written under a temporary
    name, then renamed, so the collector never reads half a path)."""
    spool.mkdir(parents=True, exist_ok=True)
    name = f"{time.time_ns()}-{os.getpid()}-{secrets.token_hex(4)}"
    temporary = spool / f"{name}.tmp"
    temporary.write_text(str(path), encoding="utf-8")
    handed = spool / f"{name}.path"
    os.rename(temporary, handed)
    return handed


def drain_spool(spool):
    """Claim every handed-over path, oldest first. A spool file is claimed by
    renaming it - exactly one of the collector and the writer taking it back
    (see collect()) can win. Leftovers older than STALE_LOCK_SECONDS (from a
    crashed collector) are dropped."""
    paths = []
    if not spool.is_dir():
        return paths
    for entry in sorted(spool.glob("*.path")):
        claimed = entry.with_name(f"{entry.stem}.{os.getpid()}.claimed")
        try:
            os.rename(entry, claimed)
        except OSError:
            continue
        try:
            if time.time() - claimed.stat().st_mtime <= STALE_LOCK_SECONDS:
                paths.append(Path(claimed.read_text(encoding="utf-8").strip()))
        finally:
            claimed.unlink(missing_ok=True)
    return paths


def collect(path, directory=None, quiet_window=None, clock=time.monotonic, sleep=time.sleep):
    """Become the collector and return every collected path (this one
    first), or hand `path` over to the running collector and return None."""
    directory = state_dir() if directory is None else directory
    quiet_window = QUIET_WINDOW if quiet_window is None else quiet_window
    directory.mkdir(parents=True, exist_ok=True)
    lock, spool = directory / LOCK_NAME, directory / SPOOL_NAME
    path = path.absolute()

    while True:
        if try_lock(lock):
            break
        handed = hand_over(path, spool)
        state = read_lock(lock)
        if state is not None and not lock_is_stale(*state):
            return None  # the collector will pick it up
        # The collector let go before our path arrived - take it back,
        # unless it was claimed after all, and try to collect ourselves.
        try:
            handed.unlink()
        except FileNotFoundError:
            return None

    print("Collecting the selected files ...")
    paths, last_arrival = [path], clock()
    try:
        while clock() - last_arrival < quiet_window:
            arrived = drain_spool(spool)
            if arrived:
                paths.extend(arrived)
                last_arrival = clock()
            sleep(POLL_INTERVAL)
    finally:
        lock.unlink(missing_ok=True)
    paths.extend(drain_spool(spool))  # handed over just before the release
    return paths


# --- command -----------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Summarize documents and suggest next actions via Claude - several files are "
        "summarized into one combined summary"
    )
    parser.add_argument(
        "path",
        nargs="+",
        help=f"the documents to summarize ({', '.join(sorted(EXTRACTORS))}); quote paths with spaces "
        "when giving more than one",
    )
    parser.add_argument(
        "--collect",
        action="store_true",
        help="for the File Explorer menu: collect the paths of other instances started for the same "
        "selection and summarize them together",
    )
    args = parser.parse_args(argv)

    if args.collect and inside_batch():
        print("Not summarized: --collect can't be used from a queued run.")
        sys.exit(1)
    if args.collect:
        paths = collect(Path(" ".join(args.path)))
        if paths is None:
            print("Handed over to the summarizator already collecting this selection.")
            sys.exit(HANDED_OVER_EXIT_CODE)
    else:
        paths = parse_paths(args.path)
        refusal = queued_run_refusal(paths) if inside_batch() else None
        if refusal:
            print(refusal)
            sys.exit(1)

    ensure_allowed("summarizator")
    record_usage("summarizator")
    try:
        summary, saved = summarize_paths(paths)
    except SummarizatorError as error:
        print(error)
        sys.exit(1)

    print()
    print(summary)
    print()
    print(f"Saved: {saved}")


if __name__ == "__main__":
    main()
