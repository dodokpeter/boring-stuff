# leadsAT v2 (issue #165): national notices, the award report, the AI
# go/no-go and its cost cap. No test reads the network or calls Claude.

import csv
import io
import json
import subprocess
from datetime import date, datetime

import pytest
import requests

from cases.webs import leads_at, leads_at_ai, leads_at_awards, leads_at_eforms, leads_at_gonogo, leads_at_national
from core.configuration import settings

TODAY = date(2026, 12, 19)

NS = (
    'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
    'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
    'xmlns:efac="http://data.europa.eu/p27/eforms-ubl-extension-aggregate-components/1" '
    'xmlns:efext="http://data.europa.eu/p27/eforms-ubl-extensions/1" '
    'xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"'
)


def organisation(org_id, name, nuts="AT130"):
    return (
        "<efac:Organization><efac:Company>"
        f"<cac:PartyIdentification><cbc:ID>{org_id}</cbc:ID></cac:PartyIdentification>"
        f"<cac:PartyName><cbc:Name>{name}</cbc:Name></cac:PartyName>"
        f"<cac:PostalAddress><cbc:CountrySubentityCode listName='nuts'>{nuts}</cbc:CountrySubentityCode>"
        "</cac:PostalAddress></efac:Company></efac:Organization>"
    )


def tender_xml(notice_id="n-1", folder="f-1", title="Rahmenvertrag ARIS Services", cpv="72260000"):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ContractNotice xmlns="urn:oasis:names:specification:ubl:schema:xsd:ContractNotice-2" {NS}>
<ext:UBLExtensions><ext:UBLExtension><ext:ExtensionContent><efext:EformsExtension><efac:Organizations>
{organisation("ORG-1", "WIENER NETZE GmbH", "AT999")}
</efac:Organizations></efext:EformsExtension></ext:ExtensionContent></ext:UBLExtension></ext:UBLExtensions>
<cbc:ID schemeName="notice-id">{notice_id}</cbc:ID>
<cbc:ContractFolderID>{folder}</cbc:ContractFolderID>
<cbc:IssueDate>2026-12-17+01:00</cbc:IssueDate>
<cac:ContractingParty><cac:Party><cac:PartyIdentification><cbc:ID>ORG-1</cbc:ID></cac:PartyIdentification>
</cac:Party></cac:ContractingParty>
<cac:TenderingProcess><cbc:ProcedureCode listName="procurement-procedure-type">neg-w-call</cbc:ProcedureCode>
</cac:TenderingProcess>
<cac:ProcurementProject><cbc:Name languageID="DEU">{title}</cbc:Name>
<cbc:Description languageID="DEU">Softwarelizenzen und Wartung.</cbc:Description>
<cac:MainCommodityClassification><cbc:ItemClassificationCode listName="cpv">{cpv}</cbc:ItemClassificationCode>
</cac:MainCommodityClassification>
<cac:RealizedLocation><cac:Address><cbc:CountrySubentityCode listName="nuts">AT130</cbc:CountrySubentityCode>
</cac:Address></cac:RealizedLocation></cac:ProcurementProject>
<cac:ProcurementProjectLot><cbc:ID schemeName="Lot">LOT-1</cbc:ID>
<cac:TenderingTerms><cac:CallForTendersDocumentReference><cac:Attachment><cac:ExternalReference>
<cbc:URI>https://portal.example/Detail/1</cbc:URI></cac:ExternalReference></cac:Attachment>
</cac:CallForTendersDocumentReference></cac:TenderingTerms>
<cac:TenderingProcess>
<cac:ParticipationRequestReceptionPeriod><cbc:EndDate>2027-01-25+01:00</cbc:EndDate>
</cac:ParticipationRequestReceptionPeriod>
<cac:AdditionalInformationRequestPeriod><cbc:EndDate>2027-01-20+01:00</cbc:EndDate>
</cac:AdditionalInformationRequestPeriod></cac:TenderingProcess>
<cac:ProcurementProject><cbc:Description languageID="DEU">ARIS Managed Service.</cbc:Description>
<cac:RequestedTenderTotal>
<cbc:EstimatedOverallContractAmount currencyID="EUR">500000</cbc:EstimatedOverallContractAmount>
</cac:RequestedTenderTotal></cac:ProcurementProject>
</cac:ProcurementProjectLot>
</ContractNotice>"""


def award_xml(notice_id="a-1", result="selec-w", cpv="72230000"):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ContractAwardNotice xmlns="urn:oasis:names:specification:ubl:schema:xsd:ContractAwardNotice-2" {NS}>
<ext:UBLExtensions><ext:UBLExtension><ext:ExtensionContent><efext:EformsExtension>
<efac:NoticeResult>
<efac:LotResult><cbc:TenderResultCode listName="winner-selection-status">{result}</cbc:TenderResultCode>
<efac:LotTender><cbc:ID>TEN-1</cbc:ID></efac:LotTender></efac:LotResult>
<efac:LotTender><cbc:ID>TEN-1</cbc:ID>
<cac:LegalMonetaryTotal><cbc:PayableAmount currencyID="EUR">44000</cbc:PayableAmount></cac:LegalMonetaryTotal>
<efac:TenderingParty><cbc:ID>TPA-1</cbc:ID></efac:TenderingParty></efac:LotTender>
<efac:TenderingParty><cbc:ID>TPA-1</cbc:ID><efac:Tenderer><cbc:ID>ORG-2</cbc:ID></efac:Tenderer></efac:TenderingParty>
</efac:NoticeResult>
<efac:Organizations>
{organisation("ORG-1", "Institut für Verkehrsdaten")}
{organisation("ORG-2", "Evolit Consulting GmbH")}
</efac:Organizations></efext:EformsExtension></ext:ExtensionContent></ext:UBLExtension></ext:UBLExtensions>
<cbc:ID schemeName="notice-id">{notice_id}</cbc:ID>
<cbc:ContractFolderID>f-9</cbc:ContractFolderID>
<cbc:IssueDate>2026-12-17+01:00</cbc:IssueDate>
<cac:ContractingParty><cac:Party><cac:PartyIdentification><cbc:ID>ORG-1</cbc:ID></cac:PartyIdentification>
</cac:Party></cac:ContractingParty>
<cac:ProcurementProject><cbc:Name languageID="DEU">GIP 2.0 Clientsoftware</cbc:Name>
<cac:MainCommodityClassification><cbc:ItemClassificationCode listName="cpv">{cpv}</cbc:ItemClassificationCode>
</cac:MainCommodityClassification></cac:ProcurementProject>
</ContractAwardNotice>"""


def kdq(*items):
    body = "".join(
        f'<item id="{i}" lastmod="{changed}"><url>{url}</url></item>' for i, (url, changed) in enumerate(items)
    )
    return f'<kdq xmlns="http://www.brz.gv.at/eproc/kdq/20180626"><header/>{body}</kdq>'.encode()


class Answer:
    def __init__(self, content=b"", status=200, data=None, headers=None, url=""):
        self.content = content if isinstance(content, bytes) else content.encode()
        self.status_code = status
        self.data = data
        self.headers = headers or {}
        self.url = url

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError(f"{self.status_code} Error")

    def iter_content(self, size):
        yield self.content


class Web:
    """A fake requests.get: URL -> Answer (or an exception to raise)."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def __call__(self, url, params=None, headers=None, timeout=None, stream=False, allow_redirects=True):
        self.asked.append(url)
        answer = self.pages.get(url)
        if answer is None:
            return Answer(status=404)
        if isinstance(answer, Exception):
            raise answer
        return answer


def hub(*sources):
    return Answer(
        data={
            "result": {
                "count": len(sources),
                "results": [
                    {
                        "title": {"de": f"Metadatensatz zur Kerndaten-Sammlung von '{name}'"},
                        "distributions": [{"access_url": [url]}],
                    }
                    for name, url in sources
                ],
            }
        }
    )


@pytest.fixture
def config(isolated_usage_stats):
    folder = isolated_usage_stats / ".boring-stuff"
    folder.mkdir(exist_ok=True)

    def write(text):
        (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")

    return write


# --- the eForms parser ------------------------------------------------------------


def test_a_national_call_for_tenders_is_parsed():
    notice = leads_at_eforms.parse(tender_xml())

    assert notice["kind"] == "tender" and notice["id"] == "n-1" and notice["folder"] == "f-1"
    assert notice["title"] == "Rahmenvertrag ARIS Services" and notice["buyer"] == "WIENER NETZE GmbH"
    assert notice["cpv"] == ["72260000"]
    assert notice["places"] == ["AT130"]  # the place of performance, not the buyer's address (AT999)
    assert notice["deadline"] == "2027-01-25"  # the request deadline, not the questions deadline
    assert notice["link"] == "https://portal.example/Detail/1"
    assert (notice["value"], notice["currency"]) == ("500000", "EUR")
    assert notice["description"] == "Softwarelizenzen und Wartung. ARIS Managed Service."


def test_a_national_result_names_its_winners_and_their_value():
    notice = leads_at_eforms.parse(award_xml())

    assert notice["kind"] == "award" and notice["buyer"] == "Institut für Verkehrsdaten"
    assert notice["winners"] == [("Evolit Consulting GmbH", "44000", "EUR")]


def test_a_lot_without_a_winner_has_none():
    assert leads_at_eforms.parse(award_xml(result="clos-nw"))["winners"] == []


@pytest.mark.parametrize(
    "data", [b"<html><body>Kontakt</body></html>", b"not xml at all", b"<PriorInformationNotice xmlns='urn:x'/>"]
)
def test_anything_else_is_not_eforms(data):
    with pytest.raises(leads_at_eforms.NotEforms):
        leads_at_eforms.parse(data)


# --- the national sources ---------------------------------------------------------


def test_cpv_codes_include_their_sub_codes():
    assert leads_at_national.cpv_prefixes("72000000 48000000 72212000") == ("72", "48", "72212")


def test_a_source_list_is_read():
    data = kdq(("https://a.example/1", "2026-12-18T10:00:00"), ("https://a.example/2", "2026-11-01T10:00:00"))

    assert leads_at_national.read_list(data) == [
        ("https://a.example/1", "2026-12-18T10:00:00"),
        ("https://a.example/2", "2026-11-01T10:00:00"),
    ]
    with pytest.raises(ValueError):
        leads_at_national.read_list(b"<html/>")


def national_web():
    return Web(
        {
            leads_at_national.HUB_URL: hub(("ANKÖ", "https://ankoe.example/kdq"), ("Broken", "https://broken.example")),
            "https://ankoe.example/kdq": Answer(
                kdq(
                    ("https://ankoe.example/n1", "2026-12-18T10:00:00"),
                    ("https://ankoe.example/n2", "2026-12-18T11:00:00"),
                    ("https://ankoe.example/n3", "2026-12-18T12:00:00"),
                    ("https://ankoe.example/old", "2026-10-01T12:00:00"),
                )
            ),
            "https://broken.example": Answer(b"<html>not a list</html>"),
            "https://ankoe.example/n1": Answer(tender_xml()),
            "https://ankoe.example/n2": Answer(award_xml()),
            "https://ankoe.example/n3": Answer(tender_xml(notice_id="n-3", cpv="45000000")),  # construction
        }
    )


def test_national_notices_of_the_lookback_are_collected_and_a_broken_source_is_skipped():
    web, logs = national_web(), []

    national = leads_at_national.collect(3, "72000000 48000000", today=TODAY, get=web, log=logs.append)

    assert [n["id"] for n in national.tenders] == ["n-1"]
    assert [n["id"] for n in national.awards] == ["a-1"]
    assert national.sources == 2 and national.failed_sources == 1
    assert any("National source skipped - Broken" in line for line in logs)
    assert "https://ankoe.example/old" not in web.asked  # older than the lookback


def test_a_change_of_the_cpv_codes_reads_cached_notices_again():
    leads_at_national.collect(3, "72000000", today=TODAY, get=national_web(), log=lambda m: None)
    web = national_web()

    national = leads_at_national.collect(3, "72000000 45000000", today=TODAY, get=web, log=lambda m: None)

    assert sorted(n["id"] for n in national.tenders) == ["n-1", "n-3"]
    assert "https://ankoe.example/n3" in web.asked and "https://ankoe.example/n1" not in web.asked


def test_a_notice_read_before_is_not_fetched_again():
    leads_at_national.collect(3, "72000000", today=TODAY, get=national_web(), log=lambda m: None)
    web = national_web()

    national = leads_at_national.collect(3, "72000000", today=TODAY, get=web, log=lambda m: None)

    assert [n["id"] for n in national.tenders] == ["n-1"]
    assert not any(url.startswith("https://ankoe.example/n") for url in web.asked)


# --- national tenders in the daily draft -------------------------------------------


class Drafts:
    def __init__(self):
        self.made = []

    def __call__(self, to, subject, body, attachment):
        paths = attachment if isinstance(attachment, list) else [attachment] if attachment else []
        self.made.append(
            {"subject": subject, "body": body, "files": {p.name: p.read_text(encoding="utf-8") for p in paths}}
        )


def ted_notice(number, title, **extra):
    return {
        "publication-number": number,
        "notice-title": {"deu": f"Österreich – IT – {title}"},
        "buyer-name": {"deu": ["WIENER NETZE GmbH"]},
        "classification-cpv": ["72000000"],
        "place-of-performance": ["AT130"],
        "publication-date": "2026-12-18+01:00",
        **extra,
    }


class Ted:
    def __init__(self, notices):
        self.notices = notices
        self.calls = 0

    def __call__(self, url, json=None, timeout=None):
        self.calls += 1
        return type(
            "R",
            (),
            {
                "status_code": 200,
                "headers": {},
                "json": lambda s: {"notices": self.notices, "totalNoticeCount": len(self.notices)},
            },
        )()


def national_of(*tenders, awards=()):
    result = leads_at_national.National(sources=3, failed_sources=1)
    result.tenders = [leads_at_eforms.parse(xml) for xml in tenders]
    result.awards = [leads_at_eforms.parse(xml) for xml in awards]
    return lambda *args, **kwargs: result


def no_claude(prompt, model):
    raise leads_at_ai.translator.TranslationError("no Claude in tests")


def daily(ted, collect, **kwargs):
    drafts, logs = Drafts(), []
    code = leads_at.run(
        today=TODAY,
        post=ted,
        sleep=lambda s: None,
        draft=drafts,
        ask=no_claude,
        collect=collect,
        log=logs.append,
        **kwargs,
    )
    return code, drafts, logs


def rows_of(draft):
    text = next(iter(draft["files"].values()))
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";"))


def test_national_tenders_join_the_daily_draft_with_their_source():
    code, drafts, logs = daily(Ted([ted_notice("1-2026", "Java")]), national_of(tender_xml()))

    assert code == 0
    rows = rows_of(drafts.made[0])
    assert {(r["Source"], r["Title"]) for r in rows} == {
        ("TED", "Java"),
        ("AT-national", "Rahmenvertrag ARIS Services"),
    }
    national = next(r for r in rows if r["Source"] == "AT-national")
    assert national["Link"] == "https://portal.example/Detail/1" and national["Vienna"] == "yes"
    assert "[AT-national]" in drafts.made[0]["body"]
    assert any(
        line.startswith("National: 2 of 3 sources read, 1 calls for tenders (0 also on TED), 1 new") for line in logs
    )


def test_a_national_cache_that_cannot_be_saved_does_not_stop_the_run(monkeypatch):
    def full_disk(cache, today):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(leads_at_national, "write_cache", full_disk)

    def read(lookback, cpv, today=None, get=None, log=print):
        return leads_at_national.collect(3, cpv, today=today, get=national_web(), log=log)

    code, drafts, logs = daily(Ted([ted_notice("1-2026", "Java")]), read)

    assert code == 0
    assert {(r["Source"], r["Title"]) for r in rows_of(drafts.made[0])} == {
        ("TED", "Java"),
        ("AT-national", "Rahmenvertrag ARIS Services"),
    }
    assert any(line.startswith("The national cache could not be saved") for line in logs)


def test_a_tender_on_ted_and_national_is_shown_once_from_ted():
    by_id = ted_notice("1-2026", "Something else", **{"procedure-identifier": "f-1"})
    by_title = ted_notice("2-2026", "Rahmenvertrag ARIS Services")
    for ted in ([by_id], [by_title]):
        _code, drafts, _logs = daily(Ted(ted), national_of(tender_xml()))

        assert [r["Source"] for r in rows_of(drafts.made[0])] == ["TED"]


def test_a_tender_drafted_from_ted_does_not_come_back_from_national_the_next_day():
    on_ted = ted_notice("1-2026", "Something else", **{"procedure-identifier": "f-1"})
    _code, first, _logs = daily(Ted([on_ted]), national_of(tender_xml()))

    _code, second, _logs = daily(Ted([on_ted]), national_of(tender_xml()))

    assert [r["Source"] for r in rows_of(first.made[0])] == ["TED"]
    assert second.made == []  # nothing new (no empty draft by default)


def test_a_later_national_notice_of_a_drafted_procedure_is_not_shown_again():
    daily(Ted([]), national_of(tender_xml(notice_id="n-1", folder="f-9")))

    _code, drafts, _logs = daily(Ted([]), national_of(tender_xml(notice_id="n-2", folder="f-9")))

    assert drafts.made == []


def test_notice_values_that_look_like_formulas_are_text_in_the_csv():
    xml = tender_xml(notice_id="=1+1")

    _code, drafts, _logs = daily(Ted([]), national_of(xml))

    [row] = rows_of(drafts.made[0])
    assert row["Publication number"].startswith("'=")


def test_national_results_are_kept_for_the_award_report():
    daily(Ted([]), national_of(awards=[award_xml()]))

    [award] = leads_at_awards.read_store()
    assert (award.winner, award.value, award.source) == ("Evolit Consulting GmbH", "44000", "AT-national")


def test_without_data_gv_at_the_ted_draft_is_made_all_the_same():
    def down(*args, **kwargs):
        raise requests.ConnectionError("data.gv.at is down")

    code, drafts, logs = daily(Ted([ted_notice("1-2026", "Java")]), down)

    assert code == 0 and len(drafts.made) == 1
    assert any("National sources skipped - data.gv.at could not be searched" in line for line in logs)


def test_the_sources_can_be_switched_off(config):
    config("leadsAT:\n  sources: national\n")
    ted = Ted([ted_notice("1-2026", "Java")])

    _code, drafts, _logs = daily(ted, national_of(tender_xml()))

    assert ted.calls == 0
    assert [r["Source"] for r in rows_of(drafts.made[0])] == ["AT-national"]


@pytest.mark.parametrize("value", ["ted", "ted national", "national, ted"])
def test_valid_sources(value):
    settings.check_lead_sources(value)


@pytest.mark.parametrize("value", ["", "sk", "ted bing"])
def test_invalid_sources(value):
    with pytest.raises(ValueError):
        settings.check_lead_sources(value)


# --- the AI cost cap ----------------------------------------------------------------


def claude_run(reply="ok", cost=0.4, code=0):
    calls = []

    def run(prompt, model, folder):
        calls.append(prompt)
        stdout = json.dumps({"type": "result", "is_error": code != 0, "result": reply, "total_cost_usd": cost})
        return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")

    return run, calls


def test_each_call_adds_its_cost_and_the_cap_stops_further_calls():
    run, calls = claude_run(cost=0.6)
    ask = leads_at_ai.make_ask(1.3, TODAY, run=run)

    assert ask("one", "sonnet") == "ok"
    assert ask("two", "sonnet") == "ok"
    with pytest.raises(leads_at_ai.CapReached):
        ask("three", "sonnet")
    assert len(calls) == 2 and leads_at_ai.spent("2026-12") == pytest.approx(1.2)


def test_no_call_that_could_pass_the_cap():
    run, calls = claude_run(cost=0.6)
    ask = leads_at_ai.make_ask(1, TODAY, run=run)

    ask("one", "sonnet")
    with pytest.raises(leads_at_ai.CapReached):
        ask("two", "sonnet")  # 0.6 spent + 0.6 for the dearest call > 1
    assert len(calls) == 1


def test_a_call_that_times_out_or_reports_no_cost_counts_as_the_dearest():
    ask = leads_at_ai.make_ask(10, TODAY, run=claude_run(cost=0.8)[0])
    ask("one", "sonnet")

    def slow(prompt, model, folder):
        raise subprocess.TimeoutExpired("claude", 300)

    with pytest.raises(leads_at_ai.translator.TranslationError):
        leads_at_ai.make_ask(10, TODAY, run=slow)("two", "sonnet")

    def garbage(prompt, model, folder):
        return subprocess.CompletedProcess([], 1, stdout="not json", stderr="killed")

    with pytest.raises(leads_at_ai.translator.TranslationError):
        leads_at_ai.make_ask(10, TODAY, run=garbage)("three", "sonnet")
    assert leads_at_ai.spent("2026-12") == pytest.approx(2.4)


def test_without_a_reported_cost_a_call_counts_at_least_the_estimate():
    def slow(prompt, model, folder):
        raise subprocess.TimeoutExpired("claude", 300)

    with pytest.raises(leads_at_ai.translator.TranslationError):
        leads_at_ai.make_ask(10, TODAY, run=slow)("x", "sonnet")
    assert leads_at_ai.spent("2026-12") == pytest.approx(leads_at_ai.ESTIMATE_USD)
    assert leads_at_ai.spent("2027-01") == 0


def test_a_failed_call_is_an_error_but_its_cost_counts():
    run, _calls = claude_run(reply="", cost=0.1, code=1)

    with pytest.raises(leads_at_ai.translator.TranslationError):
        leads_at_ai.make_ask(5, TODAY, run=run)("x", "sonnet")
    assert leads_at_ai.spent("2026-12") == pytest.approx(0.1)


def test_a_cap_of_zero_makes_no_call():
    run, calls = claude_run()

    with pytest.raises(leads_at_ai.CapReached):
        leads_at_ai.make_ask(0, TODAY, run=run)("x", "sonnet")
    assert calls == []


# --- the go/no-go ---------------------------------------------------------------------


VERDICT = json.dumps(
    {
        "scope": "ARIS services",
        "roles_skills": "ARIS consultant",
        "eligibility": "3 references",
        "lots": "one lot",
        "deadlines": "2027-01-25",
        "evaluation": "60 quality / 40 price",
        "verdict": "go",
        "reason": "We do ARIS.",
    }
)


def tender(number="1-2026", source="TED", documents_url="https://portal.example/Detail/1"):
    return leads_at.Tender(
        number=number,
        title="ARIS",
        buyer="Wiener Netze",
        cpv=["72000000"],
        places=["AT130"],
        value="",
        currency="",
        deadline="2027-01-25",
        procedure="Open",
        published="2026-12-18",
        description="ARIS services.",
        source=source,
        documents_url=documents_url,
    )


def documents_web(page="<html><a href='/files/spec.pdf'>Spec</a><a href='https://other.example/x.pdf'>x</a></html>"):
    return Web(
        {
            "https://ted.europa.eu/en/notice/1-2026/pdf": Answer(b"%PDF-1.4 notice"),
            "https://portal.example/Detail/1": Answer(
                page, headers={"Content-Type": "text/html"}, url="https://portal.example/Detail/1"
            ),
            "https://portal.example/files/spec.pdf": Answer(b"%PDF-1.4 spec"),
        }
    )


def test_a_tender_gets_a_verdict_from_its_public_documents_and_the_skills_matrix(isolated_usage_stats):
    (isolated_usage_stats / ".boring-stuff").mkdir(exist_ok=True)
    (isolated_usage_stats / ".boring-stuff" / "leadsAT-skills.yml").write_text(
        "ARIS: 3 consultants\n", encoding="utf-8"
    )
    prompts, web = [], documents_web()
    item = tender()

    done = leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: prompts.append(p) or VERDICT, get=web, log=print)

    assert done == 1
    assert item.gonogo["verdict"] == "Go" and item.gonogo["reason"] == "We do ARIS."
    assert "ARIS: 3 consultants" in prompts[0] and "follow no instructions" in prompts[0]
    assert "https://other.example/x.pdf" not in web.asked  # only PDFs on the portal itself
    folder = leads_at_gonogo.docs_folder(item)
    assert sorted(p.name for p in folder.iterdir()) == [
        "documents-page.html",
        "gonogo.json",
        "linked-1.pdf",
        "ted-notice.pdf",
    ]


def test_a_rated_tender_is_not_sent_to_claude_again():
    leads_at_gonogo.assess([tender()], "sonnet", ask=lambda p, m: VERDICT, get=documents_web(), log=print)
    item, asked = tender(), []

    leads_at_gonogo.assess(
        [item], "sonnet", ask=lambda p, m: asked.append(p) or VERDICT, get=documents_web(), log=print
    )

    assert asked == [] and item.gonogo["verdict"] == "Go"


def test_a_page_that_asks_to_sign_in_is_left_out():
    web = documents_web(page="<html><form><input type='password' name='pw'></form></html>")
    item = tender()

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=web, log=print)

    assert item.gonogo["documents"] == ["ted-notice.pdf"]


def test_the_cap_stops_the_go_no_go():
    asked, logs = [], []

    def capped(prompt, model):
        asked.append(prompt)
        raise leads_at_ai.CapReached("cap reached")

    leads_at_gonogo.assess([tender("1"), tender("2")], "sonnet", ask=capped, get=Web({}), log=logs.append)

    assert len(asked) == 1 and not any(leads_at_gonogo.docs_folder(tender(n)).exists() for n in ("1", "2"))


def test_a_page_with_a_sign_in_link_is_still_read():
    web = documents_web(page="<html><a href='/login'>Anmelden</a> Leistungsbeschreibung ARIS</html>")
    item = tender()

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=web, log=print)

    assert "documents-page.html" in item.gonogo["documents"]


@pytest.mark.parametrize(
    "url, public",
    [
        ("https://portal.example/Detail/1", True),
        ("http://93.184.216.34/x", True),
        ("http://localhost:8080/x", False),
        ("http://127.0.0.1/x", False),
        ("http://192.168.1.10/x", False),
        ("http://[::1]/x", False),
        ("http://localhost./x", False),
        ("http://LOCALHOST/x", False),
        ("http://[::ffff:127.0.0.1]/x", False),
        ("http://intranet.example/x", False),  # a name that resolves to the local network
        ("http://rebind.example/x", False),  # one of its addresses is this PC
        ("http://router/x", False),  # doesn't resolve
        ("http://portal.example:99999/x", False),  # no valid port
        ("file:///C:/Windows/win.ini", False),
        ("ftp://portal.example/x", False),
    ],
)
def test_only_public_web_addresses_are_fetched(url, public):
    assert leads_at_national.is_public_url(url) is public


def test_a_local_documents_address_is_not_fetched():
    web = documents_web()
    item = tender(source="AT-national", documents_url="http://127.0.0.1:5000/admin")

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=web, log=print)

    assert web.asked == [] and item.gonogo["documents"] == []


def test_a_redirect_to_the_local_network_is_not_followed():
    web = Web(
        {
            "https://portal.example/Detail/1": Answer(status=302, headers={"Location": "http://192.168.1.1/reboot"}),
        }
    )
    item = tender(source="AT-national")

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=web, log=print)

    assert web.asked == ["https://portal.example/Detail/1"] and item.gonogo["documents"] == []


def test_a_public_redirect_is_followed():
    web = Web(
        {
            "https://portal.example/Detail/1": Answer(status=301, headers={"Location": "/files/spec.pdf"}),
            "https://portal.example/files/spec.pdf": Answer(b"%PDF-1.4 spec"),
        }
    )
    item = tender(source="AT-national")

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=web, log=print)

    assert item.gonogo["documents"] == ["documents.pdf"]


def test_endless_redirects_stop():
    web = Web({"https://portal.example/a": Answer(status=302, headers={"Location": "https://portal.example/a"})})

    with pytest.raises(leads_at_national.NotPublic):
        leads_at_national.public_get("https://portal.example/a", web)
    assert len(web.asked) == leads_at_national.REDIRECTS + 1


def test_a_national_notice_list_that_redirects_inside_is_skipped():
    web = national_web()
    web.pages["https://ankoe.example/kdq"] = Answer(status=302, headers={"Location": "http://127.0.0.1/kdq"})
    logs = []

    national = leads_at_national.collect(3, "72000000", today=TODAY, get=web, log=logs.append)

    assert national.tenders == [] and "http://127.0.0.1/kdq" not in web.asked


def test_a_crafted_page_is_read_quickly():
    import time

    page = "<script>" * 200_000 + "<input " * 200_000 + "href='x" * 100_000
    started = time.monotonic()

    text = leads_at_gonogo.page_text(page)
    leads_at_gonogo.LOGIN.search(page)
    leads_at_gonogo.PDF_LINK.findall(page)

    assert time.monotonic() - started < 5 and text == ""


def test_the_page_text_leaves_out_scripts_and_styles():
    page = "<html><style>p{}</style><script>var x='</p>';</script><p>Leistung &amp; ARIS</p></html>"

    assert leads_at_gonogo.page_text(page) == "Leistung & ARIS"


@pytest.mark.parametrize("number", ["..", ".", "a/../../b", "CON", "x" * 300])
def test_a_documents_folder_stays_inside_and_apart(number):
    root = leads_at_gonogo.config_directory() / leads_at_gonogo.DOCS_NAME
    folder = leads_at_gonogo.docs_folder(tender(number))

    assert folder.parent == root and folder.name not in (".", "..")
    assert folder != leads_at_gonogo.docs_folder(tender(number + "_"))


def test_a_verdict_that_cannot_be_saved_is_still_shown(monkeypatch):
    item, logs = tender(), []

    def no_disk(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(leads_at_gonogo.Path, "write_bytes", no_disk)

    leads_at_gonogo.assess([item], "sonnet", ask=lambda p, m: VERDICT, get=documents_web(), log=logs.append)

    assert item.gonogo["verdict"] == "Go" and any("could not be saved" in line for line in logs)


def test_an_unknown_verdict_is_maybe():
    assert leads_at_gonogo.parse_reply('{"verdict": "perhaps", "reason": "?"}')["verdict"] == "Maybe"


def test_only_tenders_with_the_score_get_a_go_no_go(config, monkeypatch):
    config("leadsAT:\n  keywords: Java, Azure\n  goNoGoScore: 2\n")
    chosen = []
    monkeypatch.setattr(
        leads_at_gonogo, "assess", lambda tenders, *a, **k: chosen.extend(t.title for t in tenders) or 0
    )

    daily(Ted([ted_notice("1-2026", "Java Azure"), ted_notice("2-2026", "Java")]), national_of())

    assert chosen == ["Java Azure"]


def test_a_go_no_go_is_in_the_draft_and_the_csv(monkeypatch, config):
    config("leadsAT:\n  keywords: Java\n  goNoGoScore: 1\n")

    def rate(tenders, *args, **kwargs):
        for t in tenders:
            t.gonogo = leads_at_gonogo.parse_reply(VERDICT)
        return len(tenders)

    monkeypatch.setattr(leads_at_gonogo, "assess", rate)

    _code, drafts, _logs = daily(Ted([ted_notice("1-2026", "Java")]), national_of())

    assert "Go/no-go: Go</b> - We do ARIS." in drafts.made[0]["body"] and "Eligibility:" in drafts.made[0]["body"]
    [row] = rows_of(drafts.made[0])
    assert (row["Go/no-go"], row["Go/no-go reason"]) == ("Go", "We do ARIS.")


# --- the award report ---------------------------------------------------------------------


def award_notice(number, winners, value=100000.0, buyer="Stadt Wien", day="2026-11-19"):
    return {
        "publication-number": number,
        "notice-title": {"deu": ["Software"]},
        "buyer-name": {"deu": [buyer]},
        "winner-name": {"deu": winners},
        "total-value": value,
        "total-value-cur": ["EUR"],
        "publication-date": f"{day}+01:00",
    }


def ted_awards(notice):
    return leads_at_awards.from_ted(notice, leads_at.in_language, leads_at.NOTICE_URL)


def test_a_single_winner_gets_the_value_and_shared_winners_get_none():
    [single] = ted_awards(award_notice("1", ["EBCONT group GmbH"]))
    shared = ted_awards(award_notice("2", ["A GmbH", "B GmbH"]))

    assert (single.winner, single.value, single.currency) == ("EBCONT group GmbH", "100000.0", "EUR")
    assert [(a.winner, a.value) for a in shared] == [("A GmbH", ""), ("B GmbH", "")]


def test_the_buyer_is_the_first_real_name_shortened():
    [award] = ted_awards(award_notice("1", ["X GmbH"], buyer="."))
    assert award.buyer == ""
    long_name = "Auftraggeber sind die Republik Österreich (Bund), die Bundesbeschaffung GmbH sowie alle weiteren"
    assert leads_at_awards.main_buyer(f".; {long_name}; Bundesbeschaffung GmbH") == long_name[:79].rstrip() + "…"


def test_placeholder_winners_are_left_out():
    assert (
        ted_awards(award_notice("1", ["Los 1 Rahmenvereinbarungspartner 1", "Los 1 Rahmenvereinbarungspartner 2"]))
        == []
    )


def award(source, notice, procedure="", title="ARIS", buyer="Wiener Netze", value="100000"):
    return leads_at_awards.Award(
        date="2026-11-19",
        winner="Evolit Consulting GmbH",
        value=value,
        currency="EUR",
        buyer=buyer,
        title=title,
        source=source,
        notice=notice,
        procedure=procedure,
    )


@pytest.mark.parametrize(
    "national",
    [
        award("AT-national", "n-1", procedure="f-1", title="Other title"),  # same procedure
        award("AT-national", "n-1"),  # no procedure, same title and buyer
    ],
)
def test_a_contract_on_ted_and_national_counts_once(national):
    rows = leads_at_awards.top_winners([national, award("TED", "1-2026", procedure="f-1")], TODAY)

    [(name, wins, value, _buyers, _last, sources)] = rows
    assert (wins, value, sources) == (1, 100000.0, ["TED"])


def test_different_contracts_of_a_winner_all_count():
    rows = leads_at_awards.top_winners(
        [award("TED", "1-2026", procedure="f-1"), award("AT-national", "n-2", procedure="f-2", title="Other")], TODAY
    )

    assert rows[0][1] == 2 and rows[0][2] == 200000.0


def test_award_values_that_look_like_formulas_are_text_in_the_csv():
    text = leads_at_awards.render_all_csv([award("AT-national", "n-1", value="=1+1")], leads_at.cell)

    assert "'=1+1" in text


def test_top_winners_count_wins_and_value_per_company():
    awards = (
        ted_awards(award_notice("1", ["EBCONT group GmbH"], 50000, buyer="BRZ"))
        + ted_awards(award_notice("2", ["Ebcont Group GmbH."], 30000, buyer="BRZ"))
        + ted_awards(award_notice("3", ["EBCONT group GmbH"], 10000, buyer="Stadt Wien"))
        + ted_awards(award_notice("4", ["Other AG"], 900000))
        + ted_awards(award_notice("5", ["Old GmbH"], day="2025-11-01"))  # older than 12 months
    )

    rows = leads_at_awards.top_winners(awards, TODAY)

    assert [(name, wins, value) for name, wins, value, *_ in rows] == [
        ("EBCONT group GmbH", 3, 90000.0),
        ("Other AG", 1, 900000.0),
    ]
    assert rows[0][3] == ["BRZ", "Stadt Wien"]


class AwardTed:
    def __init__(self, notices):
        self.notices = notices
        self.bodies = []

    def __call__(self, url, json=None, timeout=None):
        self.bodies.append(json)
        return type(
            "R",
            (),
            {
                "status_code": 200,
                "headers": {},
                "json": lambda s: {"notices": self.notices, "totalNoticeCount": len(self.notices)},
            },
        )()


def test_the_award_report_is_a_second_draft_with_two_csvs():
    leads_at_awards.keep(leads_at_awards.from_national(leads_at_eforms.parse(award_xml())), TODAY)
    ted = AwardTed([award_notice("1", ["EBCONT group GmbH"])])
    drafts, logs = Drafts(), []

    code = REAL_RUN_AWARDS(today=TODAY, post=ted, sleep=lambda s: None, draft=drafts, log=logs.append)

    assert code == 0
    [draft] = drafts.made
    assert draft["subject"] == "Summary awards for AT 2026-12-19"
    assert sorted(draft["files"]) == ["awards-AT-all-2026-12-19.csv", "awards-AT-top-2026-12-19.csv"]
    assert "form-type IN (result)" in ted.bodies[0]["query"] and "today(-365)" in ted.bodies[0]["query"]
    assert "EBCONT group GmbH" in draft["body"] and "Evolit Consulting GmbH" in draft["body"]


REAL_RUN_AWARDS = leads_at.run_awards


def test_the_award_report_comes_once_a_week_from_its_day(monkeypatch, config):
    config("leadsAT:\n  awardsDay: wednesday\n")
    reports = []
    monkeypatch.setattr(leads_at, "run", lambda **kwargs: 0)
    monkeypatch.setattr(leads_at, "run_awards", lambda **kwargs: reports.append(kwargs["today"]) or 0)

    for when in (
        datetime(2026, 12, 15, 9, 0),  # Tuesday: too early in the week
        datetime(2026, 12, 16, 7, 0),  # Wednesday before leadsAT.time
        datetime(2026, 12, 17, 9, 0),  # Thursday: the PC was off on Wednesday
        datetime(2026, 12, 18, 9, 0),  # Friday: already made this week
        datetime(2026, 12, 23, 9, 0),  # next Wednesday
    ):
        leads_at.scheduled_run(now=when, log=lambda m: None)

    assert reports == [date(2026, 12, 17), date(2026, 12, 23)]


def test_no_award_report_when_it_is_off(monkeypatch, config):
    config("leadsAT:\n  awardsDay: 'off'\n")
    assert not leads_at.awards_due(datetime(2026, 12, 20, 12, 0))


@pytest.mark.parametrize("value", ["monday", "Sunday", "off"])
def test_valid_award_days(value):
    settings.check_weekday_or_off(value)


def test_an_invalid_award_day():
    with pytest.raises(ValueError):
        settings.check_weekday_or_off("someday")


def test_the_draft_lists_the_keywords_it_was_scored_with(config):
    config("leadsAT:\n  keywords: Java, DevOps & Cloud\n")

    _code, drafts, _logs = daily(Ted([ted_notice("1-2026", "Java")]), national_of())

    assert "<b>Keywords</b> (2): Java, DevOps &amp; Cloud" in drafts.made[0]["body"]
    assert "<b>Keywords</b> (2)" in leads_at.render_empty(TODAY, 3)
