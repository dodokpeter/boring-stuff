# summarizator (issue #80). No test here calls the real Claude: every
# `claude` call goes through a fake subprocess.run that records what it was
# given and replies with a canned summary.

import json
import re
import subprocess
import threading
import time
from email.message import EmailMessage
from pathlib import Path

import docx
import pytest

from cases.devs import summarizator
from core import stats
from core.batch_guard import IN_BATCH
from core.configuration import user_conf

DETECTION_PREFIX = "Language detection only"
REPLY = "## Summary\n- a fact\n\n## Next actions\n- [ ] do it"


class FakeClaude:
    """Stands in for subprocess.run when the command is `claude`. Long
    documents call it from several threads at once, so a reply is chosen
    from the prompt (`responder`), not from the order of the calls."""

    def __init__(self, responder=None, returncode=0, stdout=None):
        self.calls = []
        self.lock = threading.Lock()
        self.responder = responder
        self.returncode = returncode
        self.stdout = stdout
        self.detected_language = "English"

    def __call__(self, cmd, **kwargs):
        with self.lock:
            self.calls.append({"cmd": cmd, **kwargs})
        if self.stdout is None and kwargs["input"].startswith(DETECTION_PREFIX):
            return subprocess.CompletedProcess(cmd, 0, stdout=self.detected_language, stderr="")
        if self.stdout is not None:
            out, code = self.stdout, self.returncode
        elif self.responder is not None:
            out, code = self.responder(kwargs["input"])
        else:
            out, code = REPLY, self.returncode
        return subprocess.CompletedProcess(cmd, code, stdout=out, stderr="")

    @property
    def prompts(self):
        """The summarizing prompts - without the language-detection call."""
        return [call["input"] for call in self.calls if not call["input"].startswith(DETECTION_PREFIX)]

    @property
    def detection_calls(self):
        return [call for call in self.calls if call["input"].startswith(DETECTION_PREFIX)]


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(summarizator, "find_program", lambda name: "C:\\fake\\claude.exe")
    monkeypatch.setattr(summarizator.subprocess, "run", fake)
    return fake


def write_config(obj):
    user_conf.save_config(None, obj)


def make_pdf(path, page_texts):
    """A minimal PDF with a real text layer - one page per string."""
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    catalog = add(None)
    pages = add(None)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    for text in page_texts:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_ids.append(
            add(
                f"<< /Type /Page /Parent {pages} 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>".encode()
            )
        )
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages} 0 R >>".encode()
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects[pages - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


# --- text extraction ---------------------------------------------------------


def test_extract_txt_paragraphs(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("First para\nstill first.\n\n\nSecond para.\n", encoding="utf-8")

    assert summarizator.extract_units(path) == ["First para\nstill first.", "Second para."]


def test_extract_txt_falls_back_on_a_non_utf8_encoding(tmp_path):
    path = tmp_path / "old.TXT"  # extension check is case-insensitive
    path.write_bytes("Príliš žluťoučký kôň".encode("cp1250"))

    assert summarizator.extract_units(path) == ["Príliš žluťoučký kôň"]


def test_extract_md_splits_at_headings(tmp_path):
    path = tmp_path / "spec.md"
    path.write_text("Intro\n\n# One\ntext 1\n\nmore 1\n## Two\ntext 2\n", encoding="utf-8")

    assert summarizator.extract_units(path) == ["Intro", "# One\ntext 1\n\nmore 1", "## Two\ntext 2"]


def test_extract_pdf_one_unit_per_page(tmp_path):
    path = make_pdf(tmp_path / "report.pdf", ["Page one text", "Page two text"])

    assert summarizator.extract_units(path) == ["Page one text", "Page two text"]


def test_extract_docx_paragraphs_and_tables(tmp_path):
    document = docx.Document()
    document.add_paragraph("Contract between A and B.")
    document.add_paragraph("")
    document.add_paragraph("Payment due 31 December.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Price"
    table.rows[0].cells[1].text = "100 EUR"
    path = tmp_path / "contract.docx"
    document.save(path)

    assert summarizator.extract_units(path) == [
        "Contract between A and B.",
        "Payment due 31 December.",
        "Price | 100 EUR",
    ]


def make_eml(path, plain=None, html=None):
    message = EmailMessage()
    message["From"] = "Jana <jana@example.com>"
    message["To"] = "Peter <peter@example.com>"
    message["Cc"] = "Team <team@example.com>"
    message["Date"] = "Mon, 30 Nov 2026 09:00:00 +0100"
    message["Subject"] = "Budget"
    if plain:
        message.set_content(plain)
        if html:
            message.add_alternative(html, subtype="html")
    else:
        message.set_content(html, subtype="html")
    message.add_attachment(b"SECRET ATTACHMENT", maintype="application", subtype="octet-stream", filename="a.bin")
    path.write_bytes(bytes(message))
    return path


def test_extract_eml_headers_then_plain_body_without_attachments(tmp_path):
    path = make_eml(tmp_path / "mail.eml", plain="Please send the budget by Friday.", html="<p>HTML version</p>")

    units = summarizator.extract_units(path)

    assert units[0].splitlines() == [
        "From: Jana <jana@example.com>",
        "To: Peter <peter@example.com>",
        "Cc: Team <team@example.com>",
        "Date: Mon, 30 Nov 2026 09:00:00 +0100",
        "Subject: Budget",
    ]
    assert units[1:] == ["Please send the budget by Friday."]
    assert "SECRET" not in "\n".join(units)


def test_extract_eml_uses_html_body_when_there_is_no_plain_part(tmp_path):
    path = make_eml(
        tmp_path / "mail.eml", html="<html><body><p>Hello <b>Peter</b></p><script>x()</script></body></html>"
    )

    assert summarizator.extract_units(path)[1:] == ["Hello Peter"]


class FakeMessage:
    def __init__(self, body=None, html_body=None):
        self.sender = "Jana <jana@example.com>"
        self.to = "Peter <peter@example.com>"
        self.cc = None
        self.date = "2026-11-30 09:00"
        self.subject = "Budget"
        self.body = body
        self.htmlBody = html_body
        self.closed = False

    def close(self):
        self.closed = True


def test_extract_msg_headers_and_body(tmp_path, monkeypatch):
    import extract_msg

    fake = FakeMessage(body="Please approve the venue.")
    monkeypatch.setattr(extract_msg, "Message", lambda path: fake)
    path = tmp_path / "mail.msg"
    path.write_bytes(b"")

    units = summarizator.extract_units(path)

    assert units[0].splitlines() == [
        "From: Jana <jana@example.com>",
        "To: Peter <peter@example.com>",
        "Date: 2026-11-30 09:00",
        "Subject: Budget",
    ]  # empty Cc left out
    assert units[1:] == ["Please approve the venue."]
    assert fake.closed


def test_extract_msg_falls_back_to_html_bytes(tmp_path, monkeypatch):
    import extract_msg

    monkeypatch.setattr(extract_msg, "Message", lambda path: FakeMessage(html_body=b"<p>From HTML</p>"))
    path = tmp_path / "mail.msg"
    path.write_bytes(b"")

    assert summarizator.extract_units(path)[1:] == ["From HTML"]


def test_extract_html_visible_text_only(tmp_path):
    path = tmp_path / "article.htm"
    path.write_text(
        "<html><head><title>T</title><style>p{color:red}</style></head><body>"
        "<h1>Headline</h1><p>First &amp; foremost.</p><script>alert('no')</script>"
        "<div>Second   block</div></body></html>",
        encoding="utf-8",
    )

    assert summarizator.extract_units(path) == ["Headline", "First & foremost.", "Second block"]


def test_extract_rtf(tmp_path):
    path = tmp_path / "letter.rtf"
    path.write_text(
        r"{\rtf1\ansi{\fonttbl\f0\fswiss Helvetica;}\f0 Hello \b world\b0.\par\par Second.}", encoding="ascii"
    )

    assert summarizator.extract_units(path) == ["Hello world.", "Second."]


def test_unsupported_type_lists_supported_ones(tmp_path):
    path = tmp_path / "old.doc"
    path.write_bytes(b"x")

    with pytest.raises(summarizator.SummarizatorError, match=r"Unsupported file type '\.doc'.*\.docx.*\.txt"):
        summarizator.extract_units(path)


# --- configuration -----------------------------------------------------------


def test_settings_default_when_section_missing():
    assert summarizator.load_settings() == ("document", 50)


def test_settings_default_when_key_missing_and_config_not_written_back():
    write_config({"summarizator": {"language": "slovak"}})
    before = user_conf.create_config_path(None).read_text(encoding="utf-8")

    assert summarizator.load_settings() == ("slovak", 50)
    assert user_conf.create_config_path(None).read_text(encoding="utf-8") == before


def test_settings_reads_max_parts():
    write_config({"summarizator": {"maxParts": 7}})

    assert summarizator.load_settings() == ("document", 7)


@pytest.mark.parametrize("bad", ["abc", 0, -3])
def test_settings_invalid_max_parts_warns_and_uses_default(bad, capsys):
    write_config({"summarizator": {"maxParts": bad}})

    assert summarizator.load_settings()[1] == 50
    assert f"summarizator.maxParts '{bad}'" in capsys.readouterr().out


def test_language_instruction():
    assert summarizator.language_instruction("document").startswith("the same language as the document")
    assert summarizator.language_instruction("Slovak") == "Slovak"


# --- splitting -----------------------------------------------------------------


def test_short_units_are_packed_into_one_part():
    assert summarizator.split_into_parts(["a", "b", "c"], limit=100) == ["a\n\nb\n\nc"]


def test_parts_cut_only_between_units():
    units = ["page1 " * 3, "page2 " * 3, "page3 " * 3]

    parts = summarizator.split_into_parts([u.strip() for u in units], limit=40)

    assert parts == ["page1 page1 page1\n\npage2 page2 page2", "page3 page3 page3"]


def test_oversized_unit_falls_back_to_paragraphs_then_lines():
    page = "para one is here\n\npara two is here\nline b of two"

    parts = summarizator.split_into_parts([page], limit=20)

    assert parts == ["para one is here", "para two is here", "line b of two"]


def test_single_overlong_line_is_cut_after_a_sentence():
    parts = summarizator.split_into_parts(["One sentence. Two sentence. Three."], limit=15)

    assert parts == ["One sentence.", "Two sentence.", "Three."]
    assert all(len(p) <= 15 for p in parts)


# --- calling Claude ------------------------------------------------------------


def test_claude_is_called_headless_with_the_agent_no_tools_and_stdin(tmp_path, claude):
    path = tmp_path / "notes.txt"
    path.write_text("Jana sends the budget by Friday.", encoding="utf-8")

    summarizator.summarize_file(path)

    assert len(claude.detection_calls) == 1
    assert len(claude.calls) == 2
    call = claude.calls[1]
    assert call["cmd"] == [
        "C:\\fake\\claude.exe",
        "-p",
        "--agents",
        summarizator.agent_definition(),
        "--agent",
        "summarizator",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
    ]
    # Boring Stuff's own folder - not the document's, not the install's.
    assert call["cwd"] == Path.home() / ".boring-stuff"
    assert Path(call["cwd"]).is_dir()
    assert "Document: notes.txt" in call["input"]
    assert "<document>\nJana sends the budget by Friday.\n</document>" in call["input"]
    assert "Output language: English" in call["input"]  # detected, then passed explicitly
    assert "Reminder - output language: English." in call["input"]


def test_configured_language_is_passed_to_the_agent(tmp_path, claude):
    write_config({"summarizator": {"language": "slovak"}})
    path = tmp_path / "notes.txt"
    path.write_text("Hello.", encoding="utf-8")

    summarizator.summarize_file(path)

    assert "Output language: slovak" in claude.prompts[0]
    assert claude.detection_calls == []  # a configured language is used as-is


def test_agent_definition_has_no_tools():
    text = summarizator.AGENT_FILE.read_text(encoding="utf-8")

    assert "name: summarizator" in text
    assert "tools: []" in text
    assert "## Summary" in text and "## Next actions" in text


def test_agent_definition_is_passed_as_json_without_the_front_matter():
    agents = json.loads(summarizator.agent_definition())

    agent = agents["summarizator"]
    assert agent["description"].startswith("Summarizes the text of a document")
    assert agent["tools"] == []
    assert agent["prompt"].startswith("You summarize documents for a busy reader.")
    assert "name: summarizator" not in agent["prompt"]
    assert "## Next actions" in agent["prompt"]


# --- output --------------------------------------------------------------------


def test_main_prints_and_saves_beside_the_original(tmp_path, claude, capsys):
    path = tmp_path / "Contract.txt"
    path.write_text("Terms.", encoding="utf-8")
    before = path.read_bytes()

    summarizator.main([str(path)])

    saved = tmp_path / "Contract - summary.md"
    assert saved.read_text(encoding="utf-8") == REPLY + "\n"
    out = capsys.readouterr().out
    assert REPLY in out
    assert f"Saved: {saved}" in out
    assert path.read_bytes() == before


def test_existing_summary_is_never_overwritten(tmp_path, claude):
    path = tmp_path / "Contract.txt"
    path.write_text("Terms.", encoding="utf-8")
    existing = tmp_path / "Contract - summary.md"
    existing.write_text("old", encoding="utf-8")

    _summary, saved = summarizator.summarize_file(path)

    assert existing.read_text(encoding="utf-8") == "old"
    assert saved == tmp_path / "Contract - summary (1).md"


def test_main_records_usage(tmp_path, claude):
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")

    summarizator.main([str(path)])

    assert [command for command, _ts in stats.read_usage_entries()] == ["summarizator"]


def test_path_with_spaces_split_across_arguments(tmp_path, claude):
    folder = tmp_path / "My Docs"
    folder.mkdir()
    path = folder / "a b.txt"
    path.write_text("x", encoding="utf-8")

    summarizator.main(str(path).split(" "))

    assert (folder / "a b - summary.md").is_file()


# --- error cases: message, non-zero exit, no summary file -----------------------


def assert_fails(tmp_path, capsys, argv, message):
    with pytest.raises(SystemExit) as exc_info:
        summarizator.main(argv)
    assert exc_info.value.code != 0
    assert message in capsys.readouterr().out
    assert not list(tmp_path.glob("* - summary*.md"))


def test_missing_file(tmp_path, claude, capsys):
    assert_fails(tmp_path, capsys, [str(tmp_path / "nope.txt")], "is not a file")
    assert claude.calls == []


def test_unsupported_type(tmp_path, claude, capsys):
    path = tmp_path / "a.doc"
    path.write_bytes(b"x")

    assert_fails(tmp_path, capsys, [str(path)], "Unsupported file type")
    assert claude.calls == []


def test_no_extractable_text(tmp_path, claude, capsys):
    path = make_pdf(tmp_path / "scan.pdf", ["", ""])

    assert_fails(tmp_path, capsys, [str(path)], "has no extractable text")
    assert claude.calls == []


def test_empty_text_file(tmp_path, claude, capsys):
    path = tmp_path / "empty.txt"
    path.write_text("  \n\n ", encoding="utf-8")

    assert_fails(tmp_path, capsys, [str(path)], "has no extractable text")


def test_claude_not_on_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(summarizator, "find_program", lambda name: None)
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")

    assert_fails(tmp_path, capsys, [str(path)], "'claude') was not found on PATH")


def test_failed_claude_call(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(summarizator, "find_program", lambda name: "claude")
    monkeypatch.setattr(
        summarizator.subprocess, "run", FakeClaude(returncode=1, stdout="Not logged in · Please run /login")
    )
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")

    assert_fails(tmp_path, capsys, [str(path)], "The Claude call failed: Not logged in")


def test_empty_claude_reply_is_a_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(summarizator, "find_program", lambda name: "claude")
    monkeypatch.setattr(summarizator.subprocess, "run", FakeClaude(stdout="   "))
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")

    assert_fails(tmp_path, capsys, [str(path)], "The Claude call failed")


# --- long documents ------------------------------------------------------------


def test_long_pdf_is_split_by_page_summarized_per_part_and_combined(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 30)
    claude.responder = part_responder()
    path = make_pdf(tmp_path / "Report.pdf", ["Page one has text", "Page two has text", "Page three text"])

    summary, saved = summarizator.summarize_file(path)

    assert len(claude.prompts) == 4
    part_prompts = {part_number(p): p for p in claude.prompts[:3]}
    assert sorted(part_prompts) == [1, 2, 3]
    assert "<document>\nPage one has text\n</document>" in part_prompts[1]
    assert "Page two has text" in part_prompts[2]
    assert "Page three text" in part_prompts[3]
    combine = claude.prompts[3]  # always last - only after every part is done
    assert "Combine mode" in combine
    assert '<part number="1">\nS1\n</part>' in combine and '<part number="3">\nS3\n</part>' in combine
    assert "Page one has text" not in combine  # part summaries, not the raw text
    assert summary == "COMBINED\n\n_Summarized in 3 parts._"
    assert saved.read_text(encoding="utf-8") == summary + "\n"
    out = capsys.readouterr().out
    assert "Reading Report.pdf ..." in out
    assert "3 pages, 49 characters" in out
    assert "Report.pdf - long document, split into 3 parts, summarizing up to 3 at a time" in out
    for n in (1, 2, 3):
        assert re.search(rf"Part {n}/3 done \(\d+ s\)", out)
    assert "Combining ..." in out and re.search(r"Combined \(\d+ s\)", out)
    assert re.search(r"Total time: \d+ s", out)


PART_PATTERN = re.compile(r"part (\d+) of (\d+)")


def part_number(prompt):
    match = PART_PATTERN.search(prompt)
    return int(match.group(1)) if match else None


def part_responder(delays=None, fail_part=None):
    """Reply "S<n>" to part n (after an optional per-part delay) and
    "COMBINED" to the combine call; part `fail_part` fails instead."""

    def respond(prompt):
        number = part_number(prompt)
        if number is None:
            return "COMBINED", 0
        time.sleep((delays or {}).get(number, 0))
        if number == fail_part:
            return "boom", 1
        return f"S{number}", 0

    return respond


def test_parts_run_in_parallel_and_combine_in_part_order(tmp_path, monkeypatch, claude):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 30)
    # Part 1 is slowest, so the parts finish out of order (3, 2, 1).
    claude.responder = part_responder(delays={1: 0.6, 2: 0.3, 3: 0.0})
    path = make_pdf(tmp_path / "Report.pdf", ["Page one has text", "Page two has text", "Page three text"])

    started = time.monotonic()
    summarizator.summarize_file(path)
    took = time.monotonic() - started

    assert took < 0.6 + 0.3  # sequential would take at least 0.9 s
    combine = claude.prompts[-1]
    assert combine.index("S1") < combine.index("S2") < combine.index("S3")


def test_at_most_parallel_parts_calls_run_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 20)
    monkeypatch.setattr(summarizator, "PARALLEL_PARTS", 2)
    monkeypatch.setattr(summarizator, "find_program", lambda name: "claude")
    running, peak, lock = [0], [0], threading.Lock()

    def counting_run(cmd, **kwargs):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return subprocess.CompletedProcess(cmd, 0, stdout="S", stderr="")

    monkeypatch.setattr(summarizator.subprocess, "run", counting_run)
    path = make_pdf(tmp_path / "Report.pdf", [f"Page number {n} text" for n in range(6)])

    summarizator.summarize_file(path)

    assert peak[0] == 2


def test_a_failing_part_fails_the_whole_run_without_combining(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 30)
    claude.responder = part_responder(fail_part=2)
    path = make_pdf(tmp_path / "Report.pdf", ["Page one has text", "Page two has text", "Page three text"])

    with pytest.raises(SystemExit) as exc_info:
        summarizator.main([str(path)])

    assert exc_info.value.code != 0
    assert "The Claude call failed: boom" in capsys.readouterr().out
    assert not any("Combine mode" in p for p in claude.prompts)
    assert not list(tmp_path.glob("* - summary*.md"))


def test_single_part_document_reports_its_time(tmp_path, claude, capsys):
    path = tmp_path / "a.txt"
    path.write_text("Short note.", encoding="utf-8")

    summarizator.summarize_file(path)

    out = capsys.readouterr().out
    assert "1 text blocks, 11 characters" in out
    assert "Summarizing ..." in out and re.search(r"Done \(\d+ s\)", out)


def test_safety_cap_refuses_without_calling_claude(tmp_path, monkeypatch, claude, capsys):
    write_config({"summarizator": {"maxParts": 2}})
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 20)
    path = make_pdf(tmp_path / "Report.pdf", ["Page one has text", "Page two has text", "Page three text"])

    assert_fails(tmp_path, capsys, [str(path)], "Report.pdf needs 3 parts, but the limit is 2.")
    assert claude.calls == []


def test_safety_cap_message_says_where_to_raise_it(tmp_path, monkeypatch, claude):
    write_config({"summarizator": {"maxParts": 1}})
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 10)
    path = tmp_path / "a.txt"
    path.write_text("first para\n\nsecond para", encoding="utf-8")

    with pytest.raises(summarizator.SummarizatorError) as exc_info:
        summarizator.summarize_file(path)

    assert "Raise summarizator.maxParts in" in str(exc_info.value)
    assert "BoringStuff.yml" in str(exc_info.value)


def test_agent_translates_the_section_headings():
    text = summarizator.AGENT_FILE.read_text(encoding="utf-8")

    assert "## Zhrnutie" in text and "## Ďalšie kroky" in text
    assert "never leave them in" in text


def test_detected_language_is_used_for_every_part_and_the_combine(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 30)
    claude.detected_language = "slovak."
    claude.responder = part_responder()
    path = make_pdf(tmp_path / "Report.pdf", ["Page one has text", "Page two has text", "Page three text"])

    summarizator.summarize_file(path)

    assert len(claude.detection_calls) == 1
    assert "Page one has text" in claude.detection_calls[0]["input"]
    assert all("Output language: Slovak" in p for p in claude.prompts)
    assert "Language: Slovak" in capsys.readouterr().out


def test_implausible_detection_reply_falls_back_to_the_document_instruction(tmp_path, claude):
    claude.detected_language = "!!!"
    path = tmp_path / "a.txt"
    path.write_text("Hello.", encoding="utf-8")

    summarizator.summarize_file(path)

    assert "Output language: the same language as the document" in claude.prompts[0]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("English", "English"),
        ("english\n", "English"),
        ("**Slovak**.", "Slovak"),
        ("## German", "German"),
        ("The text is written in English.", None),
        ("## Summary\n- a fact", None),
        ("English or German", None),
    ],
)
def test_detect_language_accepts_only_a_one_word_reply(claude, reply, expected):
    claude.detected_language = reply

    assert summarizator.detect_language("claude", "Some text.") == expected


# --- a queued run (batch) reads only files in the cloud folder ----------------------


@pytest.fixture
def queued(tmp_path, monkeypatch):
    """A queued run: BORING_STUFF_IN_BATCH set, cloud folder in tmp_path."""
    cloud = tmp_path / "cloud"
    cloud.mkdir()
    monkeypatch.setenv(IN_BATCH, "1")
    monkeypatch.setattr(summarizator, "load_cloud_folder", lambda: cloud)
    return cloud


def write(path, text="Some text."):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def assert_refused(argv, claude, capsys, tmp_path, message):
    with pytest.raises(SystemExit) as exc_info:
        summarizator.main(argv)
    assert exc_info.value.code == 1
    assert message in capsys.readouterr().out
    assert claude.calls == []
    assert not list(tmp_path.rglob("*summary*.md"))


def test_queued_run_summarizes_files_inside_the_cloud_folder(queued, claude):
    a = write(queued / "a.txt")
    b = write(queued / "sub" / "b.txt")

    summarizator.main([str(a), str(b)])

    assert claude.prompts
    assert list(queued.glob("*summary*.md"))


def test_queued_run_refuses_when_one_path_is_outside(queued, claude, capsys, tmp_path):
    inside = write(queued / "a.txt")
    private = write(tmp_path / "private" / "secret.txt")

    assert_refused([str(inside), str(private)], claude, capsys, tmp_path, "is outside")


def test_queued_run_refuses_a_relative_path(queued, claude, capsys, tmp_path, monkeypatch):
    write(queued / "a.txt")
    monkeypatch.chdir(queued)

    assert_refused(["a.txt"], claude, capsys, tmp_path, "is not a full path")


def test_queued_run_refuses_dot_dot_out_of_the_cloud_folder(queued, claude, capsys, tmp_path):
    write(tmp_path / "private" / "secret.txt")
    sneaky = queued / ".." / "private" / "secret.txt"

    assert_refused([str(sneaky)], claude, capsys, tmp_path, "is outside")


def test_queued_run_refuses_collect(queued, claude, capsys, tmp_path):
    path = write(queued / "a.txt")

    assert_refused(["--collect", str(path)], claude, capsys, tmp_path, "--collect")


def test_outside_a_queued_run_any_folder_still_works(tmp_path, claude, monkeypatch):
    monkeypatch.delenv(IN_BATCH, raising=False)
    monkeypatch.setattr(summarizator, "load_cloud_folder", lambda: tmp_path / "cloud")
    path = write(tmp_path / "private" / "doc.txt")

    summarizator.main([str(path)])

    assert (tmp_path / "private" / "doc - summary.md").is_file()
