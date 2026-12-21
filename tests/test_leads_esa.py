# leadsESA (issue #170): open ESA tenders and calls for proposals from
# esa-star in their own Outlook draft. The answers are saved samples of
# esa-star's real interface (tests/data/leads_esa/, descriptions cut);
# no test reads the network or calls Claude.

import csv
import io
import json
from datetime import date, datetime
from pathlib import Path

import pytest
import requests

from cases.webs import leads_at, leads_at_ai, leads_at_schedule, leads_esa
from tests.test_leads_at import Drafts, no_claude

DATA = Path(__file__).with_name("data") / "leads_esa"
NOW = datetime(2026, 12, 20, 9, 0)
TODAY = NOW.date()
ESA = leads_esa.ESA


def sample(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class Answer:
    def __init__(self, status_code, data=None, text=None):
        self.status_code = status_code
        self.data = data
        self.text = text

    def json(self):
        if self.text is not None:
            raise ValueError("not JSON")
        return self.data


class FakeEsa:
    """esa-star: the saved samples, or the answers given for a URL part."""

    def __init__(self, competitions=None, calls=None, countries=None, fail=None):
        self.answers = {
            "tType=5": competitions if competitions is not None else sample("competitions.json"),
            "tType=7": calls if calls is not None else sample("calls.json"),
            "/countries": countries if countries is not None else sample("countries.json"),
        }
        self.fail = fail or {}
        self.urls = []

    def __call__(self, url, headers=None, timeout=None):
        assert url.startswith(leads_esa.SITE + "/api/")
        assert "User-Agent" in headers
        self.urls.append(url)
        for part, answer in self.fail.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        for part, data in self.answers.items():
            if part in url:
                return Answer(200, data)
        raise AssertionError(f"unexpected URL {url}")


def esa_run(esa=None, drafts=None, **kwargs):
    logs = []
    kwargs.setdefault("ask", no_claude)
    code = leads_esa.run(
        now=NOW, get=esa or FakeEsa(), sleep=lambda s: None, draft=drafts or Drafts(), log=logs.append, **kwargs
    )
    return code, logs


def rows(draft):
    return list(csv.DictReader(io.StringIO(draft["csv"].lstrip("\ufeff")), delimiter=";"))


@pytest.fixture
def config(isolated_usage_stats):
    folder = isolated_usage_stats / ".boring-stuff"
    folder.mkdir(exist_ok=True)

    def write(text):
        (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")

    return write


def test_open_items_for_at_and_sk_that_match_are_drafted_on_their_own(config):
    drafts = Drafts()

    code, logs = esa_run(drafts=drafts)

    assert code == 0
    [draft] = drafts.made
    assert draft["subject"] == "Summary leads for ESA 2026-12-20"
    assert draft["name"] == "leads-ESA-2026-12-20.csv"
    numbers = [row["TA number"] for row in rows(draft)]
    # 1-13709 is open to FR and others only, 1-13686 closed in November, 1-9294 is cancelled
    assert "1-13709" not in numbers and "1-13686" not in numbers and "1-9294" not in numbers
    assert {"1-13710", "1-13719"} <= set(numbers)
    by_number = {row["TA number"]: row for row in rows(draft)}
    assert by_number["1-13710"]["Eligible countries"] == "AT"
    assert by_number["1-13719"]["Eligible countries"] == "AT, SK"
    assert by_number["1-13710"]["Type"] == "Open competition"
    assert by_number["1-13710"]["Link"] == leads_esa.DETAIL_URL.format(id=sample("competitions.json")["items"][0]["id"])
    assert "Keywords</b> (17)" in draft["body"]
    assert "ESA: 5 open competitions issued, 2 open to AT, SK." in logs


def test_items_are_sorted_by_score_then_deadline(config):
    drafts = Drafts()

    esa_run(drafts=drafts)

    found = rows(drafts.made[0])
    keys = [(-int(row["Score"]), row["Deadline"]) for row in found]
    assert keys == sorted(keys)
    assert all(int(row["Score"]) >= 1 for row in found)


def test_a_call_without_a_country_list_is_kept_and_marked_not_stated(config):
    config("leadsESA:\n  minScore: 0\n")
    drafts = Drafts()

    esa_run(drafts=drafts)

    by_number = {row["TA number"]: row for row in rows(drafts.made[0])}
    assert by_number["5-50214"]["Eligible countries"] == "not stated"
    assert by_number["5-50214"]["Type"] == "Call for proposals"


def test_min_score_leaves_out_items_with_too_few_keywords(config):
    config("leadsESA:\n  keywords: software\n  minScore: 1\n")
    drafts = Drafts()

    esa_run(drafts=drafts)

    assert [row["TA number"] for row in rows(drafts.made[0])] == ["1-13710"]
    assert rows(drafts.made[0])[0]["Keywords"] == "software"


def test_the_score_counts_keywords_in_the_title_and_the_description():
    item = leads_esa.EsaItem(
        "1", "Ground data platform", "ESA", [], [], "", "", "", "", "", description="Written in Java on AWS."
    )

    leads_esa.score(item, ["Java", "AWS", "Python", "data platform"])

    assert item.score == 3 and item.matched == ["Java", "AWS", "data platform"]


def test_other_countries_can_be_configured(config):
    config("leadsESA:\n  countries: DE\n  minScore: 0\n")
    drafts = Drafts()

    esa_run(drafts=drafts)

    by_number = {row["TA number"]: row for row in rows(drafts.made[0])}
    assert by_number["1-13710"]["Eligible countries"] == "DE"
    assert "1-13709" not in by_number  # FR and others, not DE


def test_a_second_run_drafts_no_item_twice(config):
    first, second = Drafts(), Drafts()
    esa_run(drafts=first)

    code, logs = esa_run(drafts=second)

    assert code == 0 and second.made == []
    assert "No new ESA items - no draft (leadsESA.emptyDraft: off)." in logs
    assert set(leads_at.read_seen(ESA)) == {row["TA number"] for row in rows(first.made[0])}
    assert leads_at.seen_path(ESA).name == "leadsESA-seen.json"


def test_the_esa_state_is_apart_from_at_and_sk(config):
    esa_run()

    assert leads_at.read_seen(leads_at.AT) == {} and leads_at.read_seen(leads_at.SK) == {}


def test_dry_run_prints_and_remembers_nothing(config):
    drafts = Drafts()

    code, logs = esa_run(drafts=drafts, dry_run=True)

    assert code == 0 and drafts.made == []
    assert any("INDEPENDENT SOFTWARE VERIFICATION" in line and "[Open competition; AT]" in line for line in logs)
    assert "Dry run: no draft made, nothing remembered." in logs
    assert leads_at.read_seen(ESA) == {}


def test_a_changed_interface_is_logged_and_makes_no_draft(config):
    drafts = Drafts()
    changed = {"start": 0, "results": []}

    code, logs = esa_run(FakeEsa(competitions=changed), drafts)

    assert code == 1 and drafts.made == []
    assert "ERROR: esa-star's tender list has changed shape (no items or total) - no draft was made." in logs


def test_an_item_without_its_fields_is_a_changed_interface(config):
    broken = sample("competitions.json")
    del broken["items"][0]["closingDate"]

    code, logs = esa_run(FakeEsa(competitions=broken))

    assert code == 1
    assert any("changed shape (an item without tanumber, id, title, closingDate)" in line for line in logs)


def test_an_answer_that_is_not_json_is_a_changed_interface(config):
    code, logs = esa_run(FakeEsa(fail={"tType=7": Answer(200, text="<html>")}))

    assert code == 1
    assert any("not JSON" in line and "no draft was made" in line for line in logs)


def test_a_failing_interface_is_tried_again_then_logged(config):
    esa = FakeEsa(fail={"/countries": requests.ConnectionError("down")})

    code, logs = esa_run(esa)

    assert code == 1
    assert len(esa.urls) == leads_esa.TRIES
    assert "ERROR: esa-star could not be read (down) - no draft was made." in logs


def test_an_unknown_country_is_named(config):
    config("leadsESA:\n  countries: AT, XX\n")

    code, logs = esa_run()

    assert code == 1
    assert "ERROR: esa-star knows no country XX (leadsESA.countries) - no draft was made." in logs


def test_every_page_is_read(config):
    full = sample("competitions.json")
    first = dict(full, take=2, total=len(full["items"]), items=full["items"][:2])
    rest = dict(full, start=2, take=2, total=len(full["items"]), items=full["items"][2:])

    class Paged(FakeEsa):
        def __call__(self, url, headers=None, timeout=None):
            if "tType=5" in url:
                self.urls.append(url)
                return Answer(200, first if "/filter/50/0?" in url else rest)
            return super().__call__(url, headers, timeout)

    esa = Paged()
    found = leads_esa.collect(NOW, get=esa, sleep=lambda s: None, log=lambda m: None)

    assert [u for u in esa.urls if "tType=5" in u] == [
        leads_esa.LIST_URL.format(take=50, offset=0, kind=5),
        leads_esa.LIST_URL.format(take=50, offset=2, kind=5),
    ]
    assert {"1-13710", "1-13719"} <= {item.number for item in found}


def test_the_next_page_starts_after_the_items_received(config):
    full = sample("competitions.json")
    answers = {
        0: dict(full, take=2, total=len(full["items"]), items=full["items"][:2]),
        2: dict(full, take=2, total=len(full["items"]), items=full["items"][2:]),
    }

    class Short(FakeEsa):
        def __call__(self, url, headers=None, timeout=None):
            if "tType=5" in url:
                offset = int(url.split("/filter/50/")[1].split("?")[0])
                return Answer(200, answers[offset]) if offset in answers else Answer(400, text="offset")
            return super().__call__(url, headers, timeout)

    found = leads_esa.collect(NOW, get=Short(), sleep=lambda s: None, log=lambda m: None)

    assert {"1-13710", "1-13719"} <= {item.number for item in found}


def test_too_many_pages_make_no_half_digest(config, monkeypatch):
    monkeypatch.setattr(leads_esa, "MAX_PAGES", 1)
    full = sample("competitions.json")
    first = dict(full, total=len(full["items"]) + 100)

    code, logs = esa_run(FakeEsa(competitions=first))

    assert code == 1
    assert any("not all could be read" in line and "no draft was made" in line for line in logs)


def test_a_closing_time_with_a_time_zone_is_compared_in_local_time(config):
    data = sample("competitions.json")
    for item in data["items"]:
        if item["tanumber"] == "1-13710":
            item["closingDate"] = "2099-01-28T13:00:00Z"
        if item["tanumber"] == "1-13719":
            item["closingDate"] = "2001-01-28T13:00:00+01:00"
    drafts = Drafts()

    code, logs = esa_run(FakeEsa(competitions=data), drafts)

    assert code == 0
    numbers = [row["TA number"] for row in rows(drafts.made[0])]
    assert "1-13710" in numbers
    assert "1-13719" not in numbers


def test_an_item_of_an_unexpected_shape_gives_a_clear_message(config):
    data = sample("competitions.json")
    data["items"][0]["countries"] = 5

    code, logs = esa_run(FakeEsa(competitions=data))

    assert code == 1
    assert any("changed shape" in line and "no draft was made" in line for line in logs)


def test_an_item_without_a_ta_number_is_left_out_and_not_remembered(config):
    data = sample("competitions.json")
    for item in data["items"]:
        if item["tanumber"] == "1-13710":
            item["tanumber"] = None
    drafts = Drafts()

    code, logs = esa_run(FakeEsa(competitions=data), drafts)

    assert code == 0
    assert "" not in [row["TA number"] for row in rows(drafts.made[0])]
    assert "" not in leads_at.read_seen(ESA)
    assert any("without a TA number" in line for line in logs)


def test_a_failed_draft_remembers_nothing(config):
    code, logs = esa_run(drafts=Drafts(fail=True))

    assert code == 1
    assert "ERROR: the draft could not be made in Outlook: Outlook is not installed" in logs
    assert leads_at.read_seen(ESA) == {}


def test_csv_cells_that_look_like_formulas_are_text(config):
    data = sample("competitions.json")
    data["items"][0]["title"] = "=HYPERLINK(1) software"
    drafts = Drafts()

    esa_run(FakeEsa(competitions=data), drafts)

    assert "'=HYPERLINK(1) software" in [row["Title"] for row in rows(drafts.made[0])]


def test_summaries_use_the_shared_ai_cost_cap(config, monkeypatch):
    calls = []
    monkeypatch.setattr(leads_at, "default_ask", lambda today: calls.append(today) or no_claude)

    esa_run(ask=None)

    assert calls == [TODAY]
    assert leads_at_ai.spent("2026-12") == 0


def test_go_no_go_uses_the_description_only(config):
    config("leadsAT:\n  goNoGoScore: 1\n")
    prompts = []
    verdict = {"scope": "s", "roles_skills": "", "eligibility": "", "lots": "", "deadlines": "", "evaluation": ""}

    def claude(prompt, model):
        prompts.append(prompt)
        return "{}" if "<tenders>" in prompt else json.dumps(dict(verdict, verdict="Maybe", reason="r"))

    drafts, esa = Drafts(), FakeEsa()
    esa_run(esa, drafts, ask=claude)

    assert all("/api/" in url for url in esa.urls)  # no document is downloaded: they need a login
    rated = [row for row in rows(drafts.made[0]) if row["Go/no-go"]]
    assert rated and all(row["Go/no-go"] == "Maybe" for row in rated)
    assert any("(no public documents could be downloaded - use the description)" in p for p in prompts)


def test_the_daily_run_is_once_a_day_and_not_before_its_time(config, monkeypatch):
    config("leadsESA:\n  time: '08:10:00'\n")
    calls = []
    monkeypatch.setattr(leads_esa, "run", lambda **kwargs: calls.append(kwargs["today"]) or 0)

    codes = [leads_esa.scheduled_run(now=datetime(2026, 12, 20, hour, 0), log=print) for hour in (8, 9, 10)]

    assert codes == [0, 0, 0]
    assert calls == [date(2026, 12, 20)]
    assert leads_at.last_run(ESA) == date(2026, 12, 20)
    assert leads_at.last_run_path(ESA).name == "leadsESA-last-run.txt"


def test_the_esa_task_runs_leads_esa():
    xml = leads_at_schedule.task_xml("08:10:00", today=TODAY, country=ESA)

    assert "leads_esa.py" in xml and "(leadsESA)" in xml
    assert leads_at_schedule.task_name(ESA) == "BoringStuffLeadsESA"
    assert leads_at_schedule.COUNTRIES["leadsESA"] is ESA


def test_the_command_runs_with_its_options(monkeypatch):
    calls = []
    monkeypatch.setattr(leads_esa, "ensure_allowed", lambda name: calls.append(name))
    monkeypatch.setattr(leads_esa, "record_usage", lambda name: None)
    monkeypatch.setattr(leads_esa, "run", lambda **kwargs: calls.append(kwargs) or 0)

    with pytest.raises(SystemExit) as stopped:
        leads_esa.main(["--dry-run", "--no-summary"])

    assert stopped.value.code == 0
    assert calls == ["leadsESA", {"dry_run": True, "summaries": False}]


def test_boring_setup_knows_the_leadsesa_task(monkeypatch):
    from cases.devs import boring_setup

    calls = []
    monkeypatch.setattr(leads_at_schedule, "main", lambda argv, country: calls.append((argv, country.command)))

    boring_setup.run_setup("leadsESA", uninstall=False)

    assert calls == [([], "leadsESA")]
