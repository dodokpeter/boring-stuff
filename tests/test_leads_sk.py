# leadsSK (issue #168): Slovak IT tenders from TED in their own Outlook
# draft - the leadsAT code with Country SK. Its national notices and award
# report (issue #169) are tested in test_leads_sk_vestnik.py. No test reads
# the network or calls Claude.

import csv
import io
from datetime import date, datetime

import pytest

from cases.webs import leads_at, leads_at_ai, leads_at_national, leads_at_schedule, leads_sk, leads_sk_vestnik
from tests.test_leads_at import Drafts, FakeTed, no_claude, page

TODAY = date(2026, 12, 19)
SK = leads_at.SK


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No Vestník here (an empty one), never data.gv.at, and the weekly
    award report only recorded."""
    reports = []

    def no_austria(*args, **kwargs):
        raise AssertionError("leadsSK reads no Austrian national notices")

    monkeypatch.setattr(leads_at_national, "collect", no_austria)
    monkeypatch.setattr(leads_sk_vestnik, "collect", lambda *args, **kwargs: leads_sk_vestnik.National())
    monkeypatch.setattr(leads_at, "run_awards", lambda **kwargs: reports.append(kwargs) or 0)
    return reports


@pytest.fixture
def config(isolated_usage_stats):
    folder = isolated_usage_stats / ".boring-stuff"
    folder.mkdir(exist_ok=True)

    def write(text):
        (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")

    return write


def sk_notice(number, title="Slovakia – IT services – Vývoj softvéru Java", places=("SK010", "SVK"), **extra):
    data = {
        "publication-number": number,
        "notice-title": {"slk": "Slovensko – IT služby – Vývoj softvéru SK", "eng": title},
        "buyer-name": {"slk": ["Mesto Bratislava"]},
        "classification-cpv": ["72000000"],
        "place-of-performance": list(places),
        "procedure-type": "open",
        "publication-date": "2026-12-18+01:00",
        "deadline-receipt-tender-date-lot": ["2027-01-20+01:00"],
        "description-proc": {"slk": "Dodávka a údržba informačného systému."},
    }
    data.update(extra)
    return data


def sk_run(ted, drafts, country=SK, **kwargs):
    logs = []
    kwargs.setdefault("ask", no_claude)
    code = leads_at.run(
        today=TODAY, post=ted, sleep=lambda s: None, draft=drafts, log=logs.append, country=country, **kwargs
    )
    return code, logs


def rows(draft):
    return list(csv.DictReader(io.StringIO(draft["csv"].lstrip("\ufeff")), delimiter=";"))


def test_the_sk_query_searches_slovakia_and_bratislava():
    query = leads_at.build_query(30, country=SK)

    assert query == (
        "(((buyer-country IN (SVK) OR place-of-performance IN (SVK)) AND classification-cpv IN (72000000 48000000)"
        " AND form-type IN (competition)) OR (place-of-performance IN (SK01 SK010)"
        " AND classification-cpv IN (72000000 48000000) AND form-type IN (competition)))"
        " AND publication-date>=today(-30)"
    )


def test_a_slovak_tender_is_scored_marked_bratislava_and_drafted_on_its_own():
    ted, drafts = FakeTed(page([sk_notice("100-2026"), sk_notice("101-2026", "Údržba", places=("SK022",))])), Drafts()

    code, logs = sk_run(ted, drafts)

    assert code == 0
    [draft] = drafts.made
    assert draft["subject"] == "Summary leads for SK 2026-12-19" and draft["name"] == "leads-SK-2026-12-19.csv"
    assert "<b>(Bratislava)</b>" in draft["body"] and "(Vienna)" not in draft["body"]
    assert "TED and Slovak national notices" in draft["body"] and "AT-national" not in draft["body"]
    assert "<b>Keywords</b>" in draft["body"] and "softvér" in draft["body"]
    first, second = rows(draft)
    assert (first["Bratislava"], first["Publication number"], first["Score"]) == ("yes", "100-2026", "3")
    assert (second["Bratislava"], second["Score"]) == ("", "1")  # "Údržba"
    assert "Vienna" not in draft["csv"].splitlines()[0]


def test_slovak_text_is_used_when_there_is_no_english():
    notice = sk_notice("100-2026", **{"notice-title": {"slk": "Slovensko – IT služby – Údržba IS"}})

    tender = leads_at.to_tender(notice, SK)

    assert tender.title == "Údržba IS" and tender.buyer == "Mesto Bratislava"
    assert tender.description == "Dodávka a údržba informačného systému."


def test_the_sk_settings_are_its_own(config):
    config("leadsSK:\n  keywords: Java\n  recipients: sk@example.com\nleadsAT:\n  keywords: SAP\n")
    drafts = Drafts()

    sk_run(FakeTed(page([sk_notice("100-2026")])), drafts)

    assert drafts.made[0]["to"] == "sk@example.com"
    assert leads_at.keywords(SK) == ["Java"] and leads_at.keywords() == ["SAP"]


def test_a_second_run_drafts_nothing_twice_and_at_and_sk_state_are_apart(config):
    config("leadsSK:\n  emptyDraft: 'off'\nleadsAT:\n  emptyDraft: 'off'\n")
    first, second, austria = Drafts(), Drafts(), Drafts()

    sk_run(FakeTed(page([sk_notice("100-2026")])), first)
    sk_run(FakeTed(page([sk_notice("100-2026")])), second)
    no_national = lambda *args, **kwargs: leads_at_national.National()  # noqa: E731
    sk_run(FakeTed(page([sk_notice("100-2026")])), austria, country=leads_at.AT, collect=no_national)

    assert len(first.made) == 1 and second.made == []
    assert len(austria.made) == 1 and austria.made[0]["subject"].startswith("Summary leads for AT")
    assert "100-2026" in leads_at.read_seen(SK) and "100-2026" in leads_at.read_seen()
    assert leads_at.seen_path(SK).name == "leadsSK-seen.json"


def test_a_failed_sk_search_makes_no_draft_and_leaves_at_alone():
    broken = FakeTed(*[leads_at.requests.ConnectionError("offline")] * leads_at.TRIES)
    drafts = Drafts()

    code, logs = sk_run(broken, drafts)

    assert code == 1 and drafts.made == [] and any("no draft was made" in line for line in logs)
    assert not leads_at.seen_path(SK).exists() and not leads_at.seen_path().exists()


def test_the_scheduled_sk_run_has_its_own_marker_and_log(monkeypatch, offline):
    calls = []
    monkeypatch.setattr(leads_at, "run", lambda **kwargs: calls.append(kwargs["country"]) or 0)

    leads_at.scheduled_run(now=datetime(2026, 12, 19, 9, 0), country=SK)
    leads_at.scheduled_run(now=datetime(2026, 12, 19, 10, 0), country=SK)

    assert calls == [SK]
    assert [report["country"] for report in offline] == [SK]  # the week's award report, once
    assert leads_at.awards_last_run_path(SK).name == "leadsSK-awards-last-run.txt"
    assert not leads_at.awards_last_run_path().exists()
    assert leads_at.last_run_path(SK).name == "leadsSK-last-run.txt"
    assert not leads_at.last_run_path().exists()  # leadsAT's day is still to come
    leads_at.log_to_file("hello", SK)
    assert (leads_at.config_directory() / "leadsSK.log").exists()


def test_the_sk_task_runs_leads_sk_under_its_own_name():
    xml = leads_at_schedule.task_xml("08:05:00", today=TODAY, country=SK)

    assert leads_at_schedule.task_name(SK) == "BoringStuffLeadsSK"
    assert "leads_sk.py" in xml and "leadsSK" in xml and "2026-12-19T08:05:00" in xml


def test_the_ai_cost_cap_counts_at_and_sk_calls_together(config, monkeypatch):
    config("leadsAT:\n  aiMonthlyCapUsd: 5\n")
    leads_at_ai.add_cost("2026-12", 5.0)  # spent by leadsAT this month
    monkeypatch.setattr(leads_at_ai, "run_claude", lambda *a: pytest.fail("no call past the shared cap"))
    drafts = Drafts()

    sk_run(FakeTed(page([sk_notice("100-2026")])), drafts, ask=None)

    [row] = rows(drafts.made[0])
    assert row["Summary"].startswith("Dodávka a údržba")  # the description, not Claude's summary


def test_the_command_runs_leads_at_as_sk(monkeypatch):
    calls = []
    monkeypatch.setattr(leads_at.sys, "platform", "win32")
    monkeypatch.setattr(leads_at, "run", lambda **kwargs: calls.append(kwargs) or 0)

    with pytest.raises(SystemExit):
        leads_sk.main(["--dry-run", "--lookback", "30"])

    assert calls == [{"lookback": 30, "dry_run": True, "summaries": True, "country": SK}]


def test_leads_sk_awards_makes_the_sk_award_report(monkeypatch, offline):
    monkeypatch.setattr(leads_at.sys, "platform", "win32")

    with pytest.raises(SystemExit):
        leads_sk.main(["--awards", "--dry-run"])

    assert offline == [{"dry_run": True, "country": SK}]
