# PDF support for joinfiles and splitfiles (issue #74). Every PDF here is
# generated on the fly with pypdf - each page gets a distinct width, so a
# test can tell exactly which original pages ended up in which output.

import builtins
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from cases.webs import joinfiles, splitfiles

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_pdf(path, page_count, first_width=100):
    """Write a `page_count`-page PDF whose pages are first_width,
    first_width + 1, ... points wide."""
    writer = PdfWriter()
    for i in range(page_count):
        writer.add_blank_page(width=first_width + i, height=200)
    with open(path, "wb") as out:
        writer.write(out)
    return path


def page_widths(path):
    return [round(float(page.mediabox.width)) for page in PdfReader(str(path)).pages]


@pytest.fixture(autouse=True)
def no_real_config(monkeypatch):
    # Never read the developer's real BoringStuff.yml.
    monkeypatch.setattr(splitfiles, "load_config", lambda name: {})


# --- splitfiles: planning ---------------------------------------------------


@pytest.mark.parametrize(
    ("pages", "per_part", "expected"),
    [
        (25, 10, [10, 10, 5]),  # 5 >= 10/6 -> its own part
        (21, 10, [10, 11]),  # 1-page remainder folded into the last part
        (22, 10, [10, 10, 2]),  # 2 >= 1.67 -> its own part
        (30, 10, [10, 10, 10]),
        (10, 10, []),  # exactly one part -> nothing to split
        (11, 10, []),  # one part + folded remainder -> still one part
        (5, 10, []),
        (13, 6, [6, 6, 1]),  # 1 page is not *under* 6/6, so it stays its own part
    ],
)
def test_plan_pdf_parts(pages, per_part, expected):
    assert splitfiles.plan_pdf_parts(pages, per_part) == expected


def test_plan_parts_for_video_is_unchanged_by_the_shared_planner():
    assert splitfiles.plan_parts(64 * 60, 30) == [30 * 60, 34 * 60]
    assert splitfiles.plan_parts(65 * 60, 30) == [30 * 60, 30 * 60, 5 * 60]
    assert splitfiles.plan_parts(70 * 60, 30) == [30 * 60, 30 * 60, 10 * 60]


# --- splitfiles: real PDFs --------------------------------------------------


def test_split_pdf_writes_parts_with_the_right_pages(tmp_path, capsys):
    source = make_pdf(tmp_path / "report.pdf", 25)

    splitfiles.split_pdf(source, 10)

    parts_dir = tmp_path / "report - parts"
    parts = sorted(parts_dir.glob("*.pdf"))
    assert [p.name for p in parts] == ["report - part 01.pdf", "report - part 02.pdf", "report - part 03.pdf"]
    assert page_widths(parts[0]) == list(range(100, 110))
    assert page_widths(parts[1]) == list(range(110, 120))
    assert page_widths(parts[2]) == list(range(120, 125))
    assert "25 pages -> 3 parts of 10 pages (last part 5 pages)" in capsys.readouterr().out


def test_split_pdf_folds_a_one_page_tail_into_the_last_part(tmp_path):
    source = make_pdf(tmp_path / "report.pdf", 21)

    splitfiles.split_pdf(source, 10)

    parts = sorted((tmp_path / "report - parts").glob("*.pdf"))
    assert [len(page_widths(p)) for p in parts] == [10, 11]


def test_split_pdf_leaves_the_original_untouched(tmp_path):
    source = make_pdf(tmp_path / "report.pdf", 25)
    before = source.read_bytes()

    splitfiles.split_pdf(source, 10)

    assert source.read_bytes() == before


def test_split_pdf_with_nothing_to_split_writes_nothing(tmp_path, capsys):
    source = make_pdf(tmp_path / "short.pdf", 8)

    splitfiles.split_pdf(source, 10)

    assert not (tmp_path / "short - parts").exists()
    assert "8 pages - nothing to split" in capsys.readouterr().out


def test_split_pdf_refuses_a_password_protected_pdf(tmp_path, capsys):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    source = tmp_path / "locked.pdf"
    with open(source, "wb") as out:
        writer.write(out)

    with pytest.raises(SystemExit) as exc_info:
        splitfiles.split_pdf(source, 10)

    assert exc_info.value.code != 0
    assert "password-protected" in capsys.readouterr().out


def test_split_pdf_refuses_a_file_that_is_not_a_pdf(tmp_path, capsys):
    source = tmp_path / "fake.pdf"
    source.write_bytes(b"this is not a pdf")

    with pytest.raises(SystemExit) as exc_info:
        splitfiles.split_pdf(source, 10)

    assert exc_info.value.code != 0
    assert "not a readable PDF" in capsys.readouterr().out


# --- splitfiles: main() for PDFs --------------------------------------------


def test_main_pages_flag_skips_the_prompt(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "report.pdf", 25)
    monkeypatch.setattr(builtins, "input", lambda prompt="": (_ for _ in ()).throw(AssertionError("must not prompt")))

    splitfiles.main([str(source), "-p", "20"])

    parts = sorted((tmp_path / "report - parts").glob("*.pdf"))
    assert [len(page_widths(p)) for p in parts] == [20, 5]


def test_main_prompts_for_pages_with_the_default(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "report.pdf", 25)
    prompts = []

    def fake_input(prompt=""):
        prompts.append(prompt)
        return ""

    monkeypatch.setattr(builtins, "input", fake_input)

    splitfiles.main([str(source)])

    assert prompts == ["Pages per part [10]: "]
    assert len(list((tmp_path / "report - parts").glob("*.pdf"))) == 3


def test_main_pdf_default_comes_from_config(tmp_path, monkeypatch):
    monkeypatch.setattr(splitfiles, "load_config", lambda name: {"splitfiles": {"pdf_pages_per_part": 5}})
    assert splitfiles.load_default_pdf_pages() == 5
    assert splitfiles.load_default_minutes() == splitfiles.DEFAULT_MINUTES


def test_main_rejects_minutes_for_a_pdf(tmp_path, capsys):
    source = make_pdf(tmp_path / "report.pdf", 25)

    with pytest.raises(SystemExit) as exc_info:
        splitfiles.main([str(source), "-m", "30"])

    assert exc_info.value.code != 0
    assert "--minutes does not apply to .pdf files - use --pages" in capsys.readouterr().out
    assert not (tmp_path / "report - parts").exists()


def test_main_rejects_pages_for_an_mp4(tmp_path, capsys):
    source = tmp_path / "movie.mp4"
    source.write_bytes(b"")

    with pytest.raises(SystemExit) as exc_info:
        splitfiles.main([str(source), "-p", "10"])

    assert exc_info.value.code != 0
    assert "--pages does not apply to .mp4 files - use --minutes" in capsys.readouterr().out


def test_main_rejects_non_positive_pages(tmp_path, capsys):
    source = make_pdf(tmp_path / "report.pdf", 25)

    with pytest.raises(SystemExit) as exc_info:
        splitfiles.main([str(source), "-p", "0"])

    assert exc_info.value.code != 0
    assert "Pages must be a positive whole number" in capsys.readouterr().out


def test_main_unsupported_type_lists_both_supported_types(tmp_path, capsys):
    source = tmp_path / "notes.txt"
    source.write_text("x", encoding="utf-8")

    with pytest.raises(SystemExit):
        splitfiles.main([str(source)])

    assert "splitfiles supports: .mp4, .pdf" in capsys.readouterr().out


# --- joinfiles --------------------------------------------------------------


def test_joinfiles_joins_every_pdf_in_name_order(tmp_path, capsys):
    make_pdf(tmp_path / "b.pdf", 2, first_width=200)
    make_pdf(tmp_path / "a.pdf", 3, first_width=100)
    make_pdf(tmp_path / "C.PDF", 1, first_width=300)

    joinfiles.main([str(tmp_path)])

    joined = tmp_path / "joined.pdf"
    assert page_widths(joined) == [300, 100, 101, 102, 200, 201]
    out = capsys.readouterr().out
    assert out.splitlines()[:3] == ["C.PDF", "a.pdf", "b.pdf"]
    assert f"Joined 3 files into {joined}" in out


def test_joinfiles_rerun_does_not_fold_the_previous_output_back_in(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1, first_width=100)
    make_pdf(tmp_path / "b.pdf", 1, first_width=200)

    joinfiles.main([str(tmp_path)])
    joinfiles.main([str(tmp_path)])

    assert page_widths(tmp_path / "joined.pdf") == [100, 200]


def test_joinfiles_refuses_a_folder_mixing_pdf_and_m4a(tmp_path, monkeypatch, capsys):
    make_pdf(tmp_path / "a.pdf", 1)
    make_pdf(tmp_path / "b.pdf", 1)
    (tmp_path / "song.m4a").write_bytes(b"")
    calls = []
    monkeypatch.setattr(joinfiles, "join_pdfs", lambda files, output_path: calls.append(files))
    monkeypatch.setattr(joinfiles, "join_files", lambda files, output_path: calls.append(files))

    joinfiles.main([str(tmp_path)])

    assert calls == []
    assert "more than one supported file type" in capsys.readouterr().out
    assert not (tmp_path / "joined.pdf").exists()


def test_joinfiles_needs_at_least_two_pdfs(tmp_path, capsys):
    make_pdf(tmp_path / "only.pdf", 3)

    joinfiles.main([str(tmp_path)])

    assert "Found 1 .pdf file(s)" in capsys.readouterr().out
    assert not (tmp_path / "joined.pdf").exists()


def test_joinfiles_empty_folder_names_every_supported_type(tmp_path, capsys):
    joinfiles.main([str(tmp_path)])

    assert "Found 0 .m4a, .pdf file(s)" in capsys.readouterr().out


# --- real end-to-end: split then join back ----------------------------------


def test_e2e_split_then_join_round_trips_through_the_real_commands(tmp_path):
    source = make_pdf(tmp_path / "book.pdf", 21)
    # Point the subprocesses' home at tmp_path so they neither read the
    # real BoringStuff.yml nor write to the real usage stats.
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}

    def run(*args):
        result = subprocess.run([sys.executable, "-m", *args], capture_output=True, text=True, env=env, cwd=REPO_ROOT)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    run("cases.webs.splitfiles", str(source), "-p", "10")
    parts_dir = tmp_path / "book - parts"
    assert [len(page_widths(p)) for p in sorted(parts_dir.glob("*.pdf"))] == [10, 11]

    run("cases.webs.joinfiles", str(parts_dir))
    assert page_widths(parts_dir / "joined.pdf") == page_widths(source)
