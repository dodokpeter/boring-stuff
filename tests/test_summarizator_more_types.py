# summarizator: more file types (issue #81) - subtitles, logs, CSV,
# JSON/XML/YAML, .xlsx, .odt, .pptx. Every file is generated in tmp_path;
# no test calls the real Claude (subprocess.run is faked).

import subprocess
import threading
import zipfile

import openpyxl
import pptx
import pytest

from cases.devs import summarizator

DETECTION_PREFIX = "Language detection only"


class FakeClaude:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, cmd, **kwargs):
        with self.lock:
            self.calls.append(kwargs["input"])
        prompt = kwargs["input"]
        if prompt.startswith(DETECTION_PREFIX):
            reply = "English"
        elif "Combine mode" in prompt:
            reply = "## Summary\n- combined\n\n## Next actions\n- [ ] act"
        else:
            reply = "## Summary\n- part\n\n## Next actions\n- [ ] act"
        return subprocess.CompletedProcess(cmd, 0, stdout=reply, stderr="")

    @property
    def prompts(self):
        return [p for p in self.calls if not p.startswith(DETECTION_PREFIX)]


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(summarizator.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(summarizator.subprocess, "run", fake)
    return fake


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


# --- subtitles -----------------------------------------------------------------


def test_srt_keeps_only_the_spoken_lines(tmp_path):
    path = write(
        tmp_path / "film.SRT",
        "1\n00:00:01,000 --> 00:00:03,500\nHello there.\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\n<i>General</i> Kenobi!\nYou are bold.\n",
    )

    assert summarizator.extract_units(path) == ["Hello there.", "General Kenobi! You are bold."]


def test_vtt_drops_header_notes_cue_ids_and_timestamps(tmp_path):
    path = write(
        tmp_path / "talk.vtt",
        "WEBVTT - talk\n\nNOTE written by hand\n\nintro\n00:01.000 --> 00:04.000 align:start\n"
        "Welcome everyone.\n\n00:00:05.000 --> 00:00:07.000\nToday: budgets.\n",
    )

    assert summarizator.extract_units(path) == ["Welcome everyone.", "Today: budgets."]


# --- line-based: logs, JSON, XML, YAML -----------------------------------------


@pytest.mark.parametrize("name", ["app.log", "data.json", "feed.xml", "conf.yaml", "conf.yml"])
def test_line_based_types_are_read_line_by_line(tmp_path, name):
    path = write(tmp_path / name, "first line\n\nsecond line\n")

    assert summarizator.extract_units(path) == ["first line", "second line"]


def test_a_large_log_is_split_between_lines_and_joined_line_by_line(tmp_path):
    lines = [f"2026-11-30 10:00:{i:02d} INFO step {i}" for i in range(30)]
    path = write(tmp_path / "app.log", "\n".join(lines))

    parts = summarizator.split_into_parts(summarizator.extract_units(path), limit=200)

    assert len(parts) > 1
    assert all(len(p) <= 200 for p in parts)
    assert "\n".join(parts).split("\n") == lines  # nothing lost, never cut inside a line


# --- CSV -----------------------------------------------------------------------


def test_csv_rows_carry_the_header(tmp_path):
    path = write(tmp_path / "sales.csv", 'region,amount\nNorth,100\n"South, east",250\n')

    units = summarizator.extract_units(path)

    assert units == ["North | 100", "South, east | 250"]
    assert all(unit.header == "region | amount" for unit in units)


def test_csv_with_semicolons_is_sniffed(tmp_path):
    path = write(tmp_path / "sales.csv", "region;amount\nNorth;100\nSouth;250\n")

    assert summarizator.extract_units(path) == ["North | 100", "South | 250"]


def test_large_csv_repeats_the_header_in_every_part(tmp_path):
    rows = [f"row{i},{i * 10}" for i in range(40)]
    path = write(tmp_path / "sales.csv", "name,value\n" + "\n".join(rows))

    parts = summarizator.split_into_parts(summarizator.extract_units(path), limit=120)

    assert len(parts) > 2
    for part in parts:
        assert part.startswith("name | value\n")
        assert len(part) <= 120
    data_rows = [line for part in parts for line in part.split("\n")[1:]]
    assert data_rows == [row.replace(",", " | ") for row in rows]


def test_header_only_csv_is_still_summarizable(tmp_path):
    path = write(tmp_path / "empty.csv", "a,b,c\n")

    assert summarizator.extract_units(path) == ["a | b | c"]


# --- .xlsx ---------------------------------------------------------------------


def make_xlsx(path, sheets):
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    return path


def test_xlsx_reads_every_sheet_with_its_name_and_rows(tmp_path):
    path = make_xlsx(
        tmp_path / "budget.XLSX",
        {"Q1": [["item", "cost"], ["rent", 1000], ["power", None]], "Notes": [["only a header"]]},
    )

    units = summarizator.extract_units(path)

    assert units == ["rent | 1000", "power | ", "Sheet: Notes\nonly a header"]
    assert units[0].header == "Sheet: Q1\nitem | cost"


def test_large_sheet_repeats_sheet_name_and_header_in_every_part(tmp_path):
    rows = [["name", "value"]] + [[f"row{i}", i] for i in range(40)]
    path = make_xlsx(tmp_path / "big.xlsx", {"Data": rows, "Other": [["x", "y"], ["1", "2"]]})

    parts = summarizator.split_into_parts(summarizator.extract_units(path), limit=120)

    assert len(parts) > 2
    for part in parts[:-1]:
        assert part.startswith("Sheet: Data\nname | value\n")
    assert "Sheet: Other\nx | y\n1 | 2" in parts[-1]


# --- .odt ----------------------------------------------------------------------


def make_odt(path, paragraphs):
    ns = (
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
    )
    body = "".join(paragraphs)
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}>'
        f"<office:body><office:text>{body}</office:text></office:body></office:document-content>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", content)
    return path


def test_odt_reads_headings_and_paragraphs_including_spans(tmp_path):
    path = make_odt(
        tmp_path / "letter.odt",
        [
            "<text:h>Offer</text:h>",
            "<text:p>Price is <text:span>100 EUR</text:span>.</text:p>",
            "<text:p/>",
            "<text:p>Valid until Friday.</text:p>",
        ],
    )

    assert summarizator.extract_units(path) == ["Offer", "Price is 100 EUR.", "Valid until Friday."]


def test_broken_odt_is_reported(tmp_path):
    path = tmp_path / "broken.odt"
    path.write_bytes(b"not a zip")

    with pytest.raises(summarizator.SummarizatorError, match="not a readable OpenDocument"):
        summarizator.extract_units(path)


# --- .pptx ---------------------------------------------------------------------


def make_pptx(path, slides):
    presentation = pptx.Presentation()
    layout = presentation.slide_layouts[1]  # title + content
    for title, body, notes in slides:
        slide = presentation.slides.add_slide(layout)
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    presentation.save(path)
    return path


def test_pptx_reads_slides_in_order_with_speaker_notes(tmp_path):
    path = make_pptx(
        tmp_path / "deck.pptx",
        [("Plan", "Ship in Q1", "Mention the budget"), ("Risks", "Hiring", None)],
    )

    assert summarizator.extract_units(path) == [
        "Slide 1:\nPlan\nShip in Q1\nSpeaker notes: Mention the budget",
        "Slide 2:\nRisks\nHiring",
    ]


def test_large_pptx_is_split_by_slide(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(f"Title {i}", "x" * 50, None) for i in range(6)])

    parts = summarizator.split_into_parts(summarizator.extract_units(path), limit=150)

    assert len(parts) > 1
    for part in parts:
        assert part.startswith("Slide ")  # each part begins at a slide boundary


# --- dispatch, prompt, menu ----------------------------------------------------


def test_every_new_type_tells_the_agent_its_file_kind(tmp_path, claude):
    path = write(tmp_path / "app.log", "ERROR something broke\n")

    summarizator.summarize_file(path)

    assert "File type: log" in claude.prompts[0]


def test_combine_prompt_carries_the_file_kind_too(tmp_path, monkeypatch, claude, capsys):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 60)
    path = write(tmp_path / "sales.csv", "name,value\n" + "\n".join(f"row{i},{i}" for i in range(20)))

    summary, _saved = summarizator.summarize_file(path)

    combine = [p for p in claude.prompts if "Combine mode" in p]
    assert len(combine) == 1
    assert "File type: data table (CSV)" in combine[0]
    part_prompts = [p for p in claude.prompts if "Part mode" in p]
    assert all("name | value" in p for p in part_prompts)  # header repeated in every part
    assert "rows," in capsys.readouterr().out
    assert summary.endswith(f"_Summarized in {len(part_prompts)} parts._")


def test_safety_cap_applies_to_the_new_types(tmp_path, monkeypatch, claude, capsys):
    summarizator_config = {"summarizator": {"maxParts": 2}}
    monkeypatch.setattr(summarizator, "load_config", lambda name: summarizator_config)
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 40)
    path = write(tmp_path / "app.log", "\n".join(f"line number {i}" for i in range(30)))

    with pytest.raises(SystemExit) as exc_info:
        summarizator.main([str(path)])

    assert exc_info.value.code != 0
    assert "but the limit is 2" in capsys.readouterr().out
    assert claude.calls == []


def test_every_extractor_has_a_file_kind():
    assert set(summarizator.FILE_KINDS) == set(summarizator.EXTRACTORS)


@pytest.mark.parametrize(
    "ext", [".srt", ".vtt", ".log", ".csv", ".json", ".xml", ".yaml", ".yml", ".xlsx", ".odt", ".pptx"]
)
def test_new_extensions_are_supported(ext):
    assert ext in summarizator.EXTRACTORS


def test_every_prompt_tells_the_agent_the_size_of_the_whole_file(tmp_path, monkeypatch, claude):
    monkeypatch.setattr(summarizator, "PART_CHAR_LIMIT", 60)
    path = write(tmp_path / "sales.csv", "name,value\n" + "\n".join(f"row{i},{i}" for i in range(20)))

    summarizator.summarize_file(path)

    assert len(claude.prompts) > 2
    assert all("Size of the whole file: 20 rows, " in p for p in claude.prompts)
