# leadsSK's national notices and weekly award report (issue #169): the
# Vestník verejného obstarávania, read from its open data on
# data.slovensko.sk. The two issue files in tests/data/leads_sk hold real
# forms of issues 236-253/2026 (their translation texts left out). No test
# reads the network or calls Claude.

import csv
import io
import json
from datetime import date, datetime
from pathlib import Path

import pytest
import requests

from cases.webs import leads_at, leads_at_awards, leads_at_national, leads_sk_vestnik
from tests.test_leads_at_v2 import Answer, AwardTed, Drafts, Ted, award_notice, no_claude

DATA = Path(__file__).parent / "data" / "leads_sk"
TODAY = date(2026, 12, 10)
SK = leads_at.SK
CPV = "72000000 48000000"
CALLS_URL = leads_sk_vestnik.DOWNLOAD_PREFIX + "calls-0001"
RESULTS_URL = leads_sk_vestnik.DOWNLOAD_PREFIX + "results-0002"


def issue(name):
    return (DATA / name).read_bytes()


def forms(name):
    issued, found = leads_sk_vestnik.read_issue(issue(name))
    return {form["_id"]: leads_sk_vestnik.parse_form(form, issued) for form in found}


def catalogue(*issues):
    return Answer(
        data={
            "results": {
                "bindings": [
                    {"title": {"value": title}, "issued": {"value": "2026-12-09T08:54:45Z"}, "url": {"value": url}}
                    for title, url in issues
                ]
            }
        }
    )


class Vestnik:
    """A fake requests.get for the catalogue and the issue downloads."""

    def __init__(self, pages=None):
        self.pages = {
            leads_sk_vestnik.SPARQL_URL: catalogue(
                ("Vestník 246/2026", CALLS_URL), ("Vestník 240/2026", RESULTS_URL)
            ),  # newest first
            RESULTS_URL: Answer(issue("vestnik-results.json")),
            CALLS_URL: Answer(issue("vestnik-calls.json")),
        }
        self.pages.update(pages or {})
        self.asked = []
        self.queries = []

    def __call__(self, url, params=None, headers=None, timeout=None, stream=False, allow_redirects=True):
        self.asked.append(url)
        if params:
            self.queries.append(params["query"])
        answer = self.pages.get(url)
        if isinstance(answer, Exception):
            raise answer
        return answer or Answer(status=404)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    reports = []
    monkeypatch.setattr(leads_at_national, "collect", lambda *a, **k: pytest.fail("SK reads no Austrian sources"))
    monkeypatch.setattr(leads_at, "run_awards", lambda **kwargs: reports.append(kwargs) or 0)
    return reports


@pytest.fixture
def config(isolated_usage_stats):
    folder = isolated_usage_stats / ".boring-stuff"
    folder.mkdir(exist_ok=True)

    def write(text):
        (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")

    return write


def collect(web=None, logs=None, today=TODAY, cpv=CPV):
    logs = [] if logs is None else logs
    return leads_sk_vestnik.collect(3, cpv, today=today, get=web or Vestnik(), log=logs.append)


# --- reading a form --------------------------------------------------------------------


def test_a_national_call_for_tenders_is_read_from_its_form():
    call = forms("vestnik-calls.json")[1428507]

    assert call["kind"] == "tender" and call["subtype"] == "PF-SUTAZ-1"
    assert call["title"].startswith("Integrovaný softvér na monitorovanie zhody")
    assert call["buyer"] == "Ministerstvo vnútra Slovenskej republiky"  # not ÚVO, the first organisation
    assert call["cpv"][0] == "72212781" and call["deadline"] == "2026-12-17"
    assert (call["value"], call["currency"]) == ("125000", "EUR")
    assert call["link"] == "https://www.uvo.gov.sk/vestnik-a-registre/vestnik/oznamenie/detail/1428507"
    assert call["folder"] == call["notice_id"] and call["issued"] == "2026-12-03"


def test_an_above_threshold_notice_keeps_its_eforms_procedure_id():
    notice = forms("vestnik-calls.json")[1427198]

    assert notice["subtype"] == "16"
    assert notice["folder"] == "1e4886b9-61c4-4785-9b88-89781691904c"  # the same id TED has


def test_a_correction_belongs_to_the_notice_it_corrects():
    correction = forms("vestnik-calls.json")[1426957]

    assert correction["folder"] != correction["notice_id"]
    assert len(correction["folder"]) == 36  # the corrected notice's id, without its version


def test_results_name_each_winning_tender_and_its_value():
    results = forms("vestnik-results.json")

    assert results[1427059]["winners"] == [("Slovak Telekom, a.s.", "93089.28", "EUR")]  # PF-VYSLEDOK-1
    assert results[1427043]["winners"] == [("BSP Sizar, s. r. o.", "463680", "EUR")]
    assert results[1426944]["winners"] == [
        ("Alanata a. s.", "9764146.34", "EUR"),
        ("Atos Slovakia s. r. o.", "9722880", "EUR"),
    ]
    assert all(r["kind"] == "award" for r in results.values())


def test_a_result_with_no_winning_lot_names_no_winner():
    raw = json.loads(issue("vestnik-results.json"))
    form = next(i for i in raw["bulletinItemList"] if i["submissionId"] == 1426944)
    closed = json.loads(form["itemData"].replace('"selec-w"', '"clos"'))

    notice = leads_sk_vestnik.parse_form({**closed, "_id": 1426944}, "2026-12-01")

    assert notice["kind"] == "award" and notice["winners"] == []  # not every tenderer


def test_review_proceedings_in_xml_and_other_cpv_codes_are_left_out():
    issued, found = leads_sk_vestnik.read_issue(issue("vestnik-calls.json"))
    prefixes = leads_sk_vestnik.cpv_prefixes(CPV)

    assert len(found) == 6  # the XML item is not a form
    relevant = [f["_id"] for f in found if leads_sk_vestnik.relevant(leads_sk_vestnik.parse_form(f, issued), prefixes)]
    assert 1429596 not in relevant  # CPV 79952000: event services


@pytest.mark.parametrize("text", [b"<html>", b"[]", b'{"number": 1}'])
def test_a_file_that_is_not_an_issue_is_refused(text):
    with pytest.raises(ValueError):
        leads_sk_vestnik.read_issue(text)


# --- the catalogue and the cache ---------------------------------------------------------


def test_the_catalogue_is_asked_for_uvo_issues_of_the_lookback():
    web = Vestnik()

    found = leads_sk_vestnik.find_issues(date(2026, 12, 7), get=web)

    assert found == [("240/2026", RESULTS_URL), ("246/2026", CALLS_URL)]
    assert '"2026-12-07T00:00:00Z"' in web.queries[0] and leads_sk_vestnik.PUBLISHER in web.queries[0]
    assert "ORDER BY DESC(?issued)" in web.queries[0]


def test_a_long_lookback_keeps_the_newest_issues(monkeypatch):
    monkeypatch.setattr(leads_sk_vestnik, "MAX_ISSUES", 2)
    newest_first = [(f"Vestník {n}/2026", leads_sk_vestnik.DOWNLOAD_PREFIX + str(n)) for n in (253, 252, 251)]
    web = Vestnik({leads_sk_vestnik.SPARQL_URL: catalogue(*newest_first)})

    found = leads_sk_vestnik.find_issues(date(2026, 1, 1), get=web)

    assert [name for name, _ in found] == ["252/2026", "253/2026"]  # oldest first


def test_only_the_catalogues_own_download_addresses_are_used():
    web = Vestnik(
        {
            leads_sk_vestnik.SPARQL_URL: catalogue(
                ("Vestník 1/2026", "http://127.0.0.1/steal"),
                ("Vestník 2/2026", leads_sk_vestnik.DOWNLOAD_PREFIX + "x&url=http://evil"),
                ("Vestníky ÚVO SR za rok 2026", leads_sk_vestnik.DOWNLOAD_PREFIX + "year"),
                ("Vestník 3/2026", CALLS_URL),
            )
        }
    )

    assert leads_sk_vestnik.find_issues(TODAY, get=web) == [("3/2026", CALLS_URL)]


def test_national_only_calls_results_and_expired_calls_are_sorted_out():
    logs = []
    national = collect(logs=logs)

    assert (national.sources, national.failed_sources) == (2, 0)
    assert {n["id"] for n in national.tenders} == {"1427603", "1428507", "1426957"}  # PF-SUTAZ-1
    assert national.on_ted == 1  # 1427198: eForms subtype 16, TED has it
    assert national.expired == 1  # 1426361: its deadline, 1 December, had passed
    assert {n["id"] for n in national.awards} == {"1427059", "1427043", "1426944"}  # on TED or not


def test_an_issue_is_downloaded_once_and_again_when_the_cpv_codes_change():
    web = Vestnik()
    collect(web)
    collect(web)
    collect(web, cpv="72000000")

    downloads = [url for url in web.asked if url != leads_sk_vestnik.SPARQL_URL]
    assert downloads == [RESULTS_URL, CALLS_URL, RESULTS_URL, CALLS_URL]
    assert leads_sk_vestnik.cache_path().name == "leadsSK-vestnik-cache.json"


@pytest.mark.parametrize(
    "broken", [Answer(b"<html>not json</html>"), Answer(status=500), requests.ConnectionError("offline")]
)
def test_a_broken_issue_is_logged_and_skipped_and_tried_again(broken):
    logs = []
    national = collect(Vestnik({CALLS_URL: broken}), logs)

    assert (national.sources, national.failed_sources) == (2, 1)
    assert national.tenders == [] and len(national.awards) == 3  # the other issue is read
    assert any(line.startswith("Vestník 246/2026 skipped") for line in logs)
    retry = Vestnik()
    collect(retry)
    assert CALLS_URL in retry.asked and RESULTS_URL not in retry.asked


@pytest.mark.parametrize(
    "answer",
    [
        Answer(status=302, headers={"Location": "http://127.0.0.1/steal"}),
        Answer(status=302, headers={"Location": "https://intranet.example/x"}),
        Answer(b"{" + b" " * 300_000 + b"}"),
    ],
    ids=["redirect-to-this-pc", "redirect-to-the-local-network", "too-big"],
)
def test_an_issue_is_fetched_from_public_addresses_only_and_not_too_big(monkeypatch, answer):
    monkeypatch.setattr(leads_sk_vestnik, "MAX_BYTES", 200_000)  # the fixtures are smaller
    web, logs = Vestnik({CALLS_URL: answer}), []
    national = collect(web, logs)

    assert (national.sources, national.failed_sources) == (2, 1)
    assert any(line.startswith("Vestník 246/2026 skipped") for line in logs)
    assert all("127.0.0.1" not in url and "intranet" not in url for url in web.asked)  # never followed


def test_without_the_catalogue_the_reader_raises():
    with pytest.raises(requests.RequestException):
        collect(Vestnik({leads_sk_vestnik.SPARQL_URL: requests.ConnectionError("down")}))
    with pytest.raises(ValueError):
        collect(Vestnik({leads_sk_vestnik.SPARQL_URL: Answer(data=["not", "sparql"])}))


# --- in leadsSK's draft --------------------------------------------------------------------


def ted_notice(number, **extra):
    return {
        "publication-number": number,
        "notice-title": {"eng": "Slovakia – IT services – Obnova Microsoft software assurance"},
        "buyer-name": {"slk": ["Všeobecná zdravotná poisťovňa, a.s."]},
        "classification-cpv": ["72267000"],
        "place-of-performance": ["SK010"],
        "publication-date": "2026-12-03+01:00",
        **extra,
    }


def sk_daily(ted, web=None, **kwargs):
    drafts, logs = Drafts(), []

    def read(lookback, cpv, today=None, get=None, log=print):
        return leads_sk_vestnik.collect(lookback, cpv, today=today, get=web or Vestnik(), log=log)

    code = leads_at.run(
        today=TODAY,
        post=ted,
        sleep=lambda s: None,
        draft=drafts,
        ask=no_claude,
        collect=read,
        log=logs.append,
        country=SK,
        **kwargs,
    )
    return code, drafts, logs


def rows_of(draft):
    text = next(iter(draft["files"].values()))
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";"))


def test_national_calls_join_the_sk_draft_and_above_threshold_ones_come_from_ted():
    on_ted = ted_notice("808345-2026", **{"procedure-identifier": "1e4886b9-61c4-4785-9b88-89781691904c"})

    code, drafts, logs = sk_daily(Ted([on_ted]))

    assert code == 0
    rows = rows_of(drafts.made[0])
    assert [r["Source"] for r in rows].count("TED") == 1
    national = {r["Publication number"]: r for r in rows if r["Source"] == "SK-national"}
    assert set(national) == {"1427603", "1428507", "1426957"}  # 1427198 is the TED one
    assert national["1428507"]["Link"].endswith("/oznamenie/detail/1428507")
    assert "SK-national" in drafts.made[0]["body"]
    assert any(
        "1 left out: their deadline had passed" in line and "1 above-threshold left to TED" in line for line in logs
    )


def test_a_national_call_with_a_ted_copy_of_the_same_title_and_buyer_is_shown_once():
    copy = ted_notice(
        "900-2026",
        **{
            "notice-title": {
                "slk": "Slovensko – IT – Integrovaný softvér na monitorovanie zhody a riadenie bezpečnosti"
            },
            "buyer-name": {"slk": ["Ministerstvo vnútra Slovenskej republiky"]},
        },
    )
    call = forms("vestnik-calls.json")[1428507]
    copy["notice-title"]["slk"] = "Slovensko – IT – " + call["title"]

    code, drafts, logs = sk_daily(Ted([copy]))

    numbers = [r["Publication number"] for r in rows_of(drafts.made[0])]
    assert "900-2026" in numbers and "1428507" not in numbers
    assert any("(1 also on TED)" in line for line in logs)


def test_a_drafted_national_call_does_not_come_back_nor_does_its_correction(config):
    config("leadsSK:\n  emptyDraft: 'off'\n")
    sk_daily(Ted([]))
    original = json.loads(issue("vestnik-calls.json"))
    form = next(i for i in original["bulletinItemList"] if i["submissionId"] == 1428507)
    notice_id = leads_sk_vestnik.parse_form({**json.loads(form["itemData"]), "_id": 1}, "")["notice_id"]
    correction = json.loads(form["itemData"].replace(f'"value":"{notice_id}"', '"value":"ffffffff-0000"'))
    correction["components"].append({"key": "BT-758-notice", "value": f"{notice_id}-02"})
    later = {
        **original,
        "number": 250,
        "bulletinItemList": [{"itemData": json.dumps(correction), "submissionId": 1430000}],
    }
    web = Vestnik(
        {
            leads_sk_vestnik.SPARQL_URL: catalogue(("Vestník 250/2026", leads_sk_vestnik.DOWNLOAD_PREFIX + "later")),
            leads_sk_vestnik.DOWNLOAD_PREFIX + "later": Answer(json.dumps(later).encode()),
        }
    )

    code, drafts, logs = sk_daily(Ted([]), web)

    assert code == 0 and drafts.made == []  # a new form of the same notice: nothing new
    assert any("1 calls for tenders (0 also on TED), 0 new" in line for line in logs)  # read, then left out
    assert "1428507" in leads_at.read_seen(SK)


def test_a_vestnik_cache_that_cannot_be_saved_does_not_stop_the_run(monkeypatch):
    def locked(cache, today):
        raise PermissionError(13, "The file is used by another process")

    monkeypatch.setattr(leads_sk_vestnik, "write_cache", locked)

    code, drafts, logs = sk_daily(Ted([ted_notice("1-2026")]))

    assert code == 0
    sources = [r["Source"] for r in rows_of(drafts.made[0])]
    assert sources.count("TED") == 1 and sources.count("SK-national") == 3
    assert any(line.startswith("The Vestník cache could not be saved") for line in logs)


def test_without_the_vestnik_the_ted_draft_is_made_all_the_same():
    web = Vestnik({leads_sk_vestnik.SPARQL_URL: requests.ConnectionError("down")})

    code, drafts, logs = sk_daily(Ted([ted_notice("1-2026")]), web)

    assert code == 0 and len(drafts.made) == 1
    assert any("National sources skipped - the Vestník (ÚVO) could not be searched" in line for line in logs)


def test_with_sources_ted_only_the_vestnik_is_not_read(config):
    config("leadsSK:\n  sources: ted\n")
    web = Vestnik()

    sk_daily(Ted([ted_notice("1-2026")]), web)

    assert web.asked == []


# --- the SK award report -------------------------------------------------------------------


REAL_RUN_AWARDS = leads_at.run_awards


def test_national_results_are_kept_apart_from_austrias():
    sk_daily(Ted([]))

    kept = leads_at_awards.read_store("SK")
    assert {(a.winner, a.source) for a in kept} >= {("Slovak Telekom, a.s.", "SK-national")}
    assert leads_at_awards.store_path("SK").name == "leadsSK-awards.json"
    assert leads_at_awards.read_store() == []  # leadsAT's


def test_the_sk_award_report_counts_ted_and_vestnik_winners():
    sk_daily(Ted([]))
    ted = AwardTed(
        [
            award_notice("900-2026", ["Alanata, a.s."], 50000, buyer="DataCentrum", day="2026-10-01"),
            award_notice("901-2026", ["Slovak Telekom, a.s."], 1000, buyer="NTS SR", day="2026-09-01"),
        ]
    )
    drafts, logs = Drafts(), []

    code = REAL_RUN_AWARDS(today=TODAY, post=ted, sleep=lambda s: None, draft=drafts, log=logs.append, country=SK)

    assert code == 0
    [draft] = drafts.made
    assert draft["subject"] == "Summary awards for SK 2026-12-10"
    assert sorted(draft["files"]) == ["awards-SK-all-2026-12-10.csv", "awards-SK-top-2026-12-10.csv"]
    assert "buyer-country IN (SVK)" in ted.bodies[0]["query"]
    assert "Slovak IT award" in draft["body"]
    top = list(
        csv.DictReader(io.StringIO(draft["files"]["awards-SK-top-2026-12-10.csv"].lstrip("\ufeff")), delimiter=";")
    )
    alanata = next(r for r in top if r["Winner"].startswith("Alanata"))
    assert alanata["Wins"] == "2"  # "Alanata, a.s." on TED and "Alanata a. s." in the Vestník are one winner


def test_the_sk_award_report_has_its_own_day(monkeypatch, config, offline):
    config("leadsSK:\n  awardsDay: wednesday\nleadsAT:\n  awardsDay: 'off'\n")
    monkeypatch.setattr(leads_at, "run", lambda **kwargs: 0)

    leads_at.scheduled_run(now=datetime(2026, 12, 15, 9, 0), country=SK, log=lambda m: None)  # Tuesday
    leads_at.scheduled_run(now=datetime(2026, 12, 16, 9, 0), country=SK, log=lambda m: None)  # Wednesday
    leads_at.scheduled_run(now=datetime(2026, 12, 16, 9, 0), country=leads_at.AT, log=lambda m: None)

    assert [(r["today"], r["country"]) for r in offline] == [(date(2026, 12, 16), SK)]
