#! python3
# summarizator - summarize a text document and suggest next actions, via the
# "summarizator" Claude Code agent (.claude/agents/summarizator.md).
#
# summarizator <file>   summarize <file>, print the result, and save it
#                       beside the file as "<name> - summary.md"
#
# Supported types (dispatch on extension, case-insensitive - EXTRACTORS
# below): .txt .md .pdf .docx .msg .eml .html .htm .rtf. The text is
# extracted here in Python, then sent on stdin to the installed Claude Code
# CLI in headless mode:
#
#   claude -p --agent summarizator --tools "" --strict-mcp-config
#          --no-session-persistence
#
# run with the repo root as the working directory, so the project agent
# definition is found wherever the document lives. `--tools ""` disables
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
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from email import policy
from html.parser import HTMLParser
from pathlib import Path

from core.configuration.user_conf import create_config_path, load_config
from core.files import unique_path
from core.stats import record_usage

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AGENT_NAME = "summarizator"

DEFAULT_LANGUAGE = "document"
DEFAULT_MAX_PARTS = 50

# Characters of document text per Claude call - roughly 25k tokens, well
# inside the context window, leaving room for the instructions and reply.
PART_CHAR_LIMIT = 100_000

# How many part summaries run at the same time for a long document - each
# is a separate `claude -p` process (see issue #87).
PARALLEL_PARTS = 4

SUMMARY_SUFFIX = " - summary.md"


class SummarizatorError(Exception):
    """A problem to report to the user as a message + non-zero exit."""


# --- configuration -----------------------------------------------------------


def load_settings():
    """Return (language, max_parts). Every key has a code default; a missing
    key or section is never prompted for or written back, and an invalid
    maxParts only warns."""
    section = load_config(None).get("summarizator") or {}
    if not isinstance(section, dict):
        section = {}

    language = section.get("language") or DEFAULT_LANGUAGE
    if not isinstance(language, str):
        language = DEFAULT_LANGUAGE

    max_parts = section.get("maxParts", DEFAULT_MAX_PARTS)
    if isinstance(max_parts, bool) or not isinstance(max_parts, int) or max_parts <= 0:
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
}

# What kind of file the agent is reading - told to it in the prompt, since
# a log or a spreadsheet isn't summarized like prose (see "File kinds" in
# .claude/agents/summarizator.md).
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
}


# How the console names the extracted units, e.g. "247 pages".
BLOCK_NAMES = {
    ".pdf": "pages",
    ".pptx": "slides",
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
    executable = shutil.which("claude")
    if executable is None:
        raise SummarizatorError(
            "The Claude Code CLI ('claude') was not found on PATH - install it and sign in, then try again."
        )
    return executable


def run_claude(executable, prompt):
    """One headless call to the summarizator agent; returns its reply."""
    result = subprocess.run(
        [
            executable,
            "-p",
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
        cwd=REPO_ROOT,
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
LANGUAGE_NAME = re.compile(r"[A-Za-z]+")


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
    match = LANGUAGE_NAME.search(reply)
    if match is None or len(match.group(0)) > 20:
        return None
    return match.group(0).capitalize()


def elapsed(start):
    return f"{time.monotonic() - start:.0f} s"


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

    def summarize_part(number, text):
        start = time.monotonic()
        summary = run_claude(executable, document_prompt(file_name, language, text, number, total, size))
        return summary, elapsed(start)

    summaries = [None] * total
    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {executor.submit(summarize_part, n, text): n for n, text in enumerate(parts, start=1)}
        for future in as_completed(futures):
            number = futures[future]
            summary, took = future.result()  # re-raises a failed part's error
            summaries[number - 1] = summary
            print(f"Part {number}/{total} done ({took})")
    finally:
        # On a failure, don't start the parts still waiting; the ones
        # already running are left to finish.
        executor.shutdown(wait=True, cancel_futures=True)

    print("Combining ...")
    start = time.monotonic()
    combined = run_claude(executable, combine_prompt(file_name, language, summaries, size))
    print(f"Combined ({elapsed(start)})")
    return combined


# --- command -----------------------------------------------------------------


def summary_path_for(path):
    return unique_path(path.with_name(f"{path.stem}{SUMMARY_SUFFIX}"))


def summarize_file(path):
    """Summarize `path`, save the result beside it and return
    (summary_text, saved_path). Raises SummarizatorError for anything the
    user should be told about; writes nothing in that case."""
    if not path.is_file():
        raise SummarizatorError(f"'{path}' is not a file.")

    start = time.monotonic()
    print(f"Reading {path.name} ...")
    units = extract_units(path)
    block_name = BLOCK_NAMES.get(path.suffix.lower(), "text blocks")
    # Also told to the agent: a part only sees its own slice, so it can't
    # know e.g. how many rows the whole CSV has.
    size = f"{len(units)} {block_name}, {sum(map(len, units)):,} characters"
    print(f"{size} ({elapsed(start)})")
    if not units:
        raise SummarizatorError(
            f"{path.name} has no extractable text (a scanned PDF without a text layer, or an empty file?)."
        )

    language, max_parts = load_settings()
    parts = split_into_parts(units, limit=PART_CHAR_LIMIT)
    if len(parts) > max_parts:
        raise SummarizatorError(
            f"{path.name} needs {len(parts)} parts, but the limit is {max_parts}.\n"
            f"Raise summarizator.maxParts in {create_config_path(None)} to summarize it anyway."
        )

    executable = find_claude()
    if language.lower() == DEFAULT_LANGUAGE:
        detected = detect_language(executable, parts[0])
        if detected:
            print(f"Language: {detected}")
            language = detected
    summary = summarize_parts(executable, path.name, language, parts, size)
    if len(parts) > 1:
        summary += f"\n\n_Summarized in {len(parts)} parts._"

    target = summary_path_for(path)
    target.write_text(summary + "\n", encoding="utf-8")
    print(f"Total time: {elapsed(start)}")
    return summary, target


def main(argv=None):
    record_usage("summarizator")
    parser = argparse.ArgumentParser(description="Summarize a text document and suggest next actions via Claude")
    parser.add_argument("path", nargs="+", help=f"the document to summarize ({', '.join(sorted(EXTRACTORS))})")
    args = parser.parse_args(argv)
    path = Path(" ".join(args.path))

    try:
        summary, saved = summarize_file(path)
    except SummarizatorError as error:
        print(error)
        sys.exit(1)

    print()
    print(summary)
    print()
    print(f"Saved: {saved}")


if __name__ == "__main__":
    main()
