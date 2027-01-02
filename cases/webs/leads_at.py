#! python3
# leadsAT - new public IT tenders in Austria (focus: Vienna) from TED, the
# EU's Tenders Electronic Daily, and from the Austrian national notices on
# data.gv.at, put into Outlook as a draft email with a CSV attached (issues
# #163, #165). Once a week also a draft of who won such tenders.
#
# leadsAT                 search, then create the draft in Outlook (Drafts)
# leadsAT --lookback 30   search the last 30 days instead of leadsAT.lookbackDays
# leadsAT --dry-run       search and print the digest - no draft, nothing remembered
# leadsAT --no-summary    no Claude calls (TED's own description, no go/no-go)
# leadsAT --awards        the award report now, not the tender digest
# leadsAT --status        the settings and the daily task
#
# National notices (leads_at_national.py) come from every Kerndatenquelle
# registered on data.gv.at; a tender in both TED and a national source is
# shown once, from TED. Tenders whose score reaches leadsAT.goNoGoScore get
# an AI go/no-go from their public documents (leads_at_gonogo.py); every
# Claude call counts against leadsAT.aiMonthlyCapUsd (leads_at_ai.py). The
# weekly award report is leads_at_awards.py.
#
# The search is TED's anonymous Search API v3 (no key): the expert query in
# leadsAT.query, OR'ed with the same CPV codes performed in Vienna (NUTS
# AT13) whoever the buyer is, limited to the last leadsAT.lookbackDays days.
# Each tender gets a score: how many of leadsAT.keywords its title has, and
# a Summary - one sentence, the roles and the technologies - that Claude
# writes from its TED description (leads_at_summary.py; TED's description
# is shown when Claude can't). The
# draft (subject "Summary leads for AT YYYY-MM-DD") lists them by score,
# then deadline, and is saved to Outlook's Drafts folder - never sent - with
# the configured recipients filled in. A tender that was in a draft is
# remembered in ~/.boring-stuff/leadsAT-seen.json and never shown again -
# with its eForms procedure, so a later notice of the same procedure (from
# TED or a national source) isn't shown either.
# When a page of results can't be fetched (after retries), nothing is
# drafted and nothing remembered: a half digest is never made.
#
# The daily run is a Windows scheduled task (boring-setup leadsAT); it
# writes to ~/.boring-stuff/leadsAT.log. No password or key is stored:
# TED needs none, and Outlook uses the account already signed in.
#
# leadsSK (issue #168, leads_sk.py) is this same code for Slovakia: a
# Country names what differs - TED's country code, the capital marked in
# the draft (Bratislava), the second text language, the subject, the file
# names and the settings (leadsSK.*). It has its own draft, state, log,
# daily task, national notices (the Vestník, leads_sk_vestnik.py, issue
# #169) and award report; the Claude model, go/no-go, skills matrix and the
# monthly AI cost cap are leadsAT's, shared.

import argparse
import csv
import html
import io
import json
import re
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path

import requests

from cases.vocab.vocabulary import saved_value
from cases.webs import leads_at_awards
from cases.webs.leads_at_national import checked_get
from core.configuration.user_conf import config_directory, write_atomically
from core.policy import ensure_allowed, is_allowed
from core.stats import record_usage

COMMAND = "leadsAT"
SEARCH_URL = "https://api.ted.europa.eu/v3/notices/search"
NOTICE_URL = "https://ted.europa.eu/en/notice/-/detail/{number}"
VIENNA_NUTS = ("AT13", "AT130")
PAGE_SIZE = 100
MAX_PAGES = 20  # 2,000 notices: far more than a few days bring
TRIES = 4  # per page: the first try and 3 retries
TIMEOUT = 60
SEEN_NAME = "leadsAT-seen.json"
SEEN_DAYS = 365  # a remembered tender is forgotten after a year
LOG_NAME = "leadsAT.log"
LAST_RUN_NAME = "leadsAT-last-run.txt"
DRAFTED_NOT_REMEMBERED = 2  # exit code: the draft exists, so today's run is done all the same

FIELDS = [
    "publication-number",
    "notice-title",
    "buyer-name",
    "classification-cpv",
    "place-of-performance",
    "estimated-value-lot",
    "estimated-value-cur-lot",
    "deadline-receipt-tender-date-lot",
    "deadline-receipt-request-date-lot",
    "procedure-type",
    "publication-date",
    "description-proc",
    "description-lot",
    "procedure-identifier",
    "notice-identifier",
    "document-url-lot",
]

PROCEDURES = {
    "open": "Open",
    "restricted": "Restricted",
    "neg-w-call": "Negotiated with call",
    "neg-wo-call": "Negotiated without call",
    "comp-dial": "Competitive dialogue",
    "innovation": "Innovation partnership",
    "oth-single": "Other single stage",
    "oth-mult": "Other multiple stage",
}

CSV_COLUMNS = [
    "Score",
    "Vienna",
    "Source",
    "Deadline",
    "Title",
    "Summary",
    "Roles",
    "Technologies",
    "Go/no-go",
    "Go/no-go reason",
    "Buyer",
    "Value",
    "Currency",
    "Procedure",
    "CPV",
    "Place of performance",
    "Published",
    "Publication number",
    "Link",
]


@dataclass(frozen=True)
class Country:
    """What differs between the leads commands (leadsAT, leadsSK)."""

    code: str  # "AT": in the command, subject and file names
    adjective: str  # "Austrian"
    ted: str  # TED's buyer-country code: "AUT"
    capital: str  # "Vienna": marked in the draft
    capital_nuts: tuple  # ("AT13", "AT130"): its NUTS region and sub-region
    language: str  # TED's text language after English: "deu"
    national: str = ""  # where its national notices come from ("data.gv.at"); "": none, and no award report

    @property
    def command(self):
        return f"leads{self.code}"

    def setting(self, name):
        return saved_value(f"{self.command}.{name}")

    def path(self, suffix):
        """~/.boring-stuff/leadsAT<suffix>, e.g. "-seen.json"."""
        return config_directory() / f"{self.command}{suffix}"


AT = Country("AT", "Austrian", "AUT", "Vienna", VIENNA_NUTS, "deu", national="data.gv.at")
SK = Country("SK", "Slovak", "SVK", "Bratislava", ("SK01", "SK010"), "slk", national="the Vestník (ÚVO)")


class SearchError(Exception):
    """TED couldn't be searched - the message says why."""


@dataclass
class Tender:
    number: str
    title: str
    buyer: str
    cpv: list
    places: list
    value: str  # "1916400", or "" when the notice gives none
    currency: str
    deadline: str  # YYYY-MM-DD, or ""
    procedure: str
    published: str  # YYYY-MM-DD
    description: str = ""  # the buyer's own description on TED
    score: int = 0
    matched: list = field(default_factory=list)
    summary: str = ""  # Claude's, or the start of the description (leads_at_summary.py)
    roles: list = field(default_factory=list)
    technologies: list = field(default_factory=list)
    source: str = "TED"  # or "AT-national"
    url: str = ""  # the notice's page; TED's detail page when empty
    documents_url: str = ""  # where the tender documents are, as the notice says
    procedure_id: str = ""  # eForms procedure (folder) id - the same in TED and national
    notice_id: str = ""  # eForms notice id
    gonogo: dict = None  # leads_at_gonogo's template, verdict and reason
    capital_nuts: tuple = VIENNA_NUTS  # the country's capital region (Country.capital_nuts)

    @property
    def link(self):
        return self.url or NOTICE_URL.format(number=self.number)

    @property
    def in_capital(self):
        return any(place.startswith(self.capital_nuts[0]) for place in self.places)

    @property
    def vienna(self):  # leadsAT's name for it
        return self.in_capital


# --- settings -------------------------------------------------------------------


def cpv_codes(country=AT):
    return " ".join(re.split(r"[\s,;]+", str(country.setting("cpv")).strip()))


def keywords(country=AT):
    return [word.strip() for word in str(country.setting("keywords") or "").split(",") if word.strip()]


def recipients(country=AT):
    return "; ".join(
        part.strip() for part in re.split(r"[;,]", str(country.setting("recipients") or "")) if part.strip()
    )


def lookback_days(country=AT):
    return country.setting("lookbackDays")


def empty_draft(country=AT):
    return str(country.setting("emptyDraft")).strip().lower() == "on"


def sources(country=AT):
    """{"ted", "national"}, as leadsAT.sources (leadsSK.sources) names them;
    TED only for a country without national notices."""
    if not country.national:
        return {"ted"}
    return {word for word in re.split(r"[\s,;]+", str(country.setting("sources") or "").lower()) if word}


def gonogo_score():
    return saved_value("leadsAT.goNoGoScore")


def ai_cap():
    return saved_value("leadsAT.aiMonthlyCapUsd")


def build_query(lookback, query=None, cpv=None, country=AT):
    """The expert query sent to TED: leadsAT.query (with {cpv} filled in) OR
    the same CPV codes performed in the capital (Vienna), published in the
    last `lookback` days."""
    cpv = cpv if cpv is not None else cpv_codes(country)
    query = (query if query is not None else country.setting("query")).replace("{cpv}", cpv)
    capital = (
        f"place-of-performance IN ({' '.join(country.capital_nuts)}) AND classification-cpv IN ({cpv})"
        " AND form-type IN (competition)"
    )
    return f"(({query}) OR ({capital})) AND publication-date>=today(-{lookback})"


# --- TED --------------------------------------------------------------------------


def post_page(query, page, post=requests.post, sleep=time.sleep, log=print, fields=None):
    """One page of results, retried with backoff on a network error, a rate
    limit (429) or a server error (5xx). Raises SearchError."""
    body = {"query": query, "fields": fields or FIELDS, "limit": PAGE_SIZE, "page": page}
    problem, retry_after = "", None
    for attempt in range(TRIES):
        if attempt:
            sleep(wait_before_retry(attempt, retry_after))
        retry_after = None
        try:
            response = post(SEARCH_URL, json=body, timeout=TIMEOUT)
        except requests.RequestException as error:
            problem = f"TED could not be reached: {error}"
            log(f"Page {page}, try {attempt + 1}: {problem}")
            continue
        if response.status_code == 429 or response.status_code >= 500:
            problem = f"TED answered {response.status_code}"
            retry_after = response.headers.get("Retry-After")
            log(f"Page {page}, try {attempt + 1}: {problem}")
            continue
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code != 200:
            message = data.get("message") if isinstance(data, dict) else None
            raise SearchError(f"TED refused the search ({response.status_code}): {message or response.text[:300]}")
        if not isinstance(data, dict) or not isinstance(data.get("notices"), list):
            raise SearchError("TED's answer has no list of notices.")
        return data
    raise SearchError(f"{problem} - gave up after {TRIES} tries.")


def wait_before_retry(attempt, retry_after=None):
    """Seconds before retry `attempt`: TED's Retry-After if it gave one (1
    to 60), else 2, 4, 8 seconds."""
    try:
        return min(60, max(1, int(retry_after)))
    except (TypeError, ValueError):
        return 2**attempt


def search(query, post=requests.post, sleep=time.sleep, log=print, fields=None, max_pages=MAX_PAGES):
    """Every notice the query finds, page by page. Raises SearchError -
    also when a later page fails, so a half list is never used."""
    notices, page = [], 1
    while True:
        data = post_page(query, page, post=post, sleep=sleep, log=log, fields=fields)
        notices.extend(data["notices"])
        total = data.get("totalNoticeCount")
        if not data["notices"] or (isinstance(total, int) and len(notices) >= total):
            return notices
        if page >= max_pages:
            raise SearchError(f"More than {max_pages * PAGE_SIZE} notices - narrow leadsAT.query or the lookback.")
        page += 1


# --- a notice -> a tender ---------------------------------------------------------


def in_language(value, *languages):
    """A TED text field ({"deu": "...", "eng": [...]}) in the first language
    it has of `languages`, else in any; lists are joined."""
    if not isinstance(value, dict):
        return as_text(value)
    for language in (*languages, *value):
        if value.get(language):
            return as_text(value[language])
    return ""


def as_text(value):
    if isinstance(value, list):
        return "; ".join(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))
    return str(value or "").strip()


def as_list(value):
    if value is None:
        return []
    return list(dict.fromkeys(str(item) for item in (value if isinstance(value, list) else [value])))


def day(value):
    """'2027-01-11+01:00' -> '2027-01-11'."""
    return str(value)[:10]


def total_value(values, currencies):
    """The lots' estimated values added up, when they share one currency;
    else the first lot's. ("", "") when there are none."""
    amounts = []
    for value in values or []:
        try:
            amounts.append(float(value))
        except (TypeError, ValueError):
            continue
    currencies = [str(c) for c in currencies or [] if c]
    if not amounts:
        return "", ""
    if len(set(currencies)) <= 1:
        total = sum(amounts)
        return (str(int(total)) if total == int(total) else str(total)), (currencies[0] if currencies else "")
    first = amounts[0]
    return (str(int(first)) if first == int(first) else str(first)), currencies[0]


TITLE_PARTS = re.compile(r"\s+[–-]\s+")


def short_title(title):
    """TED's title without its standard start: "Austria – IT services: ...
    – Förderabwicklung" -> "Förderabwicklung". A title that doesn't have
    that shape is kept whole."""
    parts = TITLE_PARTS.split(title, maxsplit=2)
    rest = parts[2].strip(" -–") if len(parts) == 3 else ""
    return rest or title


def to_tender(notice, country=AT):
    deadlines = sorted(
        day(d)
        for d in as_list(notice.get("deadline-receipt-tender-date-lot"))
        + as_list(notice.get("deadline-receipt-request-date-lot"))
    )
    value, currency = total_value(notice.get("estimated-value-lot"), notice.get("estimated-value-cur-lot"))
    procedure = str(notice.get("procedure-type") or "")
    return Tender(
        number=str(notice.get("publication-number") or ""),
        title=short_title(in_language(notice.get("notice-title"), "eng", country.language)),
        buyer=in_language(notice.get("buyer-name"), "eng", country.language),
        cpv=as_list(notice.get("classification-cpv")),
        places=as_list(notice.get("place-of-performance")),
        value=value,
        currency=currency,
        deadline=deadlines[0] if deadlines else "",
        procedure=PROCEDURES.get(procedure, procedure),
        published=day(notice.get("publication-date") or ""),
        description=description(notice, country.language),
        documents_url=next(iter(as_list(notice.get("document-url-lot"))), ""),
        procedure_id=str(notice.get("procedure-identifier") or ""),
        notice_id=str(notice.get("notice-identifier") or ""),
        capital_nuts=country.capital_nuts,
    )


def national_tender(notice, country=AT):
    """A national call for tenders (leads_at_eforms.parse, leads_sk_vestnik.parse_form) as a Tender."""
    return Tender(
        number=notice["id"],
        title=notice["title"],
        buyer=notice["buyer"],
        cpv=notice["cpv"],
        places=notice["places"],
        value=notice["value"],
        currency=notice["currency"],
        deadline=notice["deadline"],
        procedure=PROCEDURES.get(notice["procedure"], notice["procedure"]),
        published=notice["issued"],
        description=notice["description"],
        source=f"{country.code}-national",
        url=notice["link"] or notice.get("source_url", ""),
        documents_url=notice["link"],
        procedure_id=notice["folder"],
        notice_id=notice.get("notice_id") or notice["id"],
        capital_nuts=country.capital_nuts,
    )


def same_tender_key(tender):
    """Title and buyer, without case, spaces and punctuation."""
    return re.sub(r"\W+", "", f"{tender.title}|{tender.buyer}".lower())


def not_on_ted(national, ted):
    """The national tenders that aren't also among the TED ones: same
    eForms procedure or notice id, or the same title and buyer."""
    ids = {value for t in ted for value in (t.procedure_id, t.notice_id) if value}
    keys = {same_tender_key(t) for t in ted}
    return [t for t in national if not ({t.procedure_id, t.notice_id} & ids) and same_tender_key(t) not in keys]


def description(notice, language="deu"):
    """The procedure's description, then each lot's that says more."""
    parts = [in_language(notice.get("description-proc"), "eng", language)]
    for lot in as_list(lot_texts(notice.get("description-lot"), language)):
        if lot and not any(lot in part for part in parts):
            parts.append(lot)
    return " ".join(part for part in parts if part)


def lot_texts(value, second="deu"):
    """The lot descriptions in one language (English, else `second`, else any)."""
    if isinstance(value, dict):
        for language in ("eng", second, *value):
            if value.get(language):
                return value[language]
        return []
    return value


def score(tender, words):
    """How many of `words` the title has, as whole words in any case."""
    tender.matched = [
        word for word in words if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", tender.title, re.IGNORECASE)
    ]
    tender.score = len(tender.matched)
    return tender


def ordered(tenders):
    """By score (highest first), then deadline (soonest first; none last)."""
    return sorted(tenders, key=lambda t: (-t.score, t.deadline or "9999-99-99", t.number))


# --- what was already drafted -----------------------------------------------------


def seen_path(country=AT):
    return country.path("-seen.json")


def read_seen(country=AT):
    """{publication number: the day it was first drafted}."""
    try:
        data = json.loads(seen_path(country).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


PROCEDURE = "procedure:"  # a seen key for an eForms procedure id, not a notice number


def seen_keys(tender):
    """The keys leadsAT-seen.json keeps for a drafted tender."""
    return [tender.number] + ([PROCEDURE + tender.procedure_id] if tender.procedure_id else [])


def remember(numbers, today, country=AT):
    """Add `numbers` as drafted today; entries older than a year go."""
    seen = read_seen(country)
    for number in numbers:
        seen.setdefault(number, today.isoformat())
    oldest = (today - timedelta(days=SEEN_DAYS)).isoformat()
    seen = {number: when for number, when in seen.items() if when >= oldest}
    path = seen_path(country)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(seen, indent=1, sort_keys=True) + "\n")


# --- the digest -------------------------------------------------------------------


def subject(today, country=AT):
    return f"Summary leads for {country.code} {today.isoformat()}"


def money(tender):
    if not tender.value:
        return ""
    amount = float(tender.value)
    shown = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
    return f"{shown.replace(',', ' ')} {tender.currency}".strip()


def render_html(tenders, today, lookback, country=AT):
    rows = []
    for tender in tenders:
        flags = (
            f" <b>({country.capital})</b>" if tender.in_capital else ""
        ) + f" <small>[{html.escape(tender.source)}]</small>"
        matched = f"<br><small>{html.escape(', '.join(tender.matched))}</small>" if tender.matched else ""
        rows.append(
            "<tr>"
            f"<td style='text-align:center'>{tender.score}{matched}</td>"
            f"<td><a href='{html.escape(tender.link)}'>{html.escape(tender.title or tender.number)}</a>{flags}"
            f"<br><small>{html.escape(tender.procedure)} · CPV {html.escape(', '.join(tender.cpv))}</small></td>"
            f"<td>{summary_html(tender)}</td>"
            f"<td>{html.escape(tender.buyer)}</td>"
            f"<td style='white-space:nowrap'>{html.escape(tender.deadline or '-')}</td>"
            f"<td style='white-space:nowrap'>{html.escape(money(tender) or '-')}</td>"
            "</tr>"
        )
    count = len(tenders)
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        f"<h2>{html.escape(subject(today, country))}</h2>"
        f"<p>{count} new {'tender' if count == 1 else 'tenders'} from the last {lookback} "
        f"{'day' if lookback == 1 else 'days'} ({origin(country)}), by score (keywords in "
        "the title), then deadline. The full list is in the attached CSV.</p>"
        + keywords_html(country)
        + "<table border='1' cellspacing='0' cellpadding='4' style='border-collapse:collapse'>"
        "<tr><th>Score</th><th>Tender</th><th>Summary</th><th>Buyer</th><th>Deadline</th><th>Value</th></tr>"
        + "".join(rows)
        + "</table></body></html>"
    )


def origin(country):
    return f"TED and {country.adjective} national notices" if "national" in sources(country) else "TED"


def keywords_html(country=AT):
    """The keywords the score counted (leadsAT.keywords), so the draft shows
    what it was searched with."""
    words = keywords(country)
    shown = html.escape(", ".join(words)) if words else "(none - every score is 0)"
    return f"<p><b>Keywords</b> ({len(words)}): {shown}</p>"


def summary_html(tender):
    lines = [html.escape(tender.summary)] if tender.summary else []
    if tender.roles:
        lines.append(f"<small><b>Roles:</b> {html.escape(', '.join(tender.roles))}</small>")
    if tender.technologies:
        lines.append(f"<small><b>Tech:</b> {html.escape(', '.join(tender.technologies))}</small>")
    if tender.gonogo:
        from cases.webs.leads_at_gonogo import FIELDS, LABELS

        lines.append(
            f"<b>Go/no-go: {html.escape(tender.gonogo['verdict'])}</b> - {html.escape(tender.gonogo.get('reason', ''))}"
        )
        lines += [
            f"<small><b>{LABELS[name]}:</b> {html.escape(tender.gonogo.get(name, ''))}</small>" for name in FIELDS
        ]
    return "<br>".join(lines) or "-"


def render_empty(today, lookback, country=AT):
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        f"<p>No new tenders in the last {lookback} {'day' if lookback == 1 else 'days'}.</p>"
        + keywords_html(country)
        + "</body></html>"
    )


FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(text):
    """Text from a notice, safe in a spreadsheet: a value that starts like a
    formula (=, +, -, @) gets a ' in front, so Excel shows it as text."""
    text = str(text)
    return "'" + text if text.startswith(FORMULA_START) else text


def csv_columns(country=AT):
    """CSV_COLUMNS with the country's capital in place of Vienna."""
    return [country.capital if column == "Vienna" else column for column in CSV_COLUMNS]


def render_csv(tenders, country=AT):
    """The tenders as CSV for Excel: ';' between columns, UTF-8 with BOM."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(csv_columns(country))
    for t in tenders:
        writer.writerow(
            [
                t.score,
                "yes" if t.in_capital else "",
                t.source,
                cell(t.deadline),
                cell(t.title),
                cell(t.summary),
                cell(", ".join(t.roles)),
                cell(", ".join(t.technologies)),
                (t.gonogo or {}).get("verdict", ""),
                cell((t.gonogo or {}).get("reason", "")),
                cell(t.buyer),
                cell(t.value),
                cell(t.currency),
                cell(t.procedure),
                cell(" ".join(t.cpv)),
                cell(" ".join(t.places)),
                cell(t.published),
                cell(t.number),
                cell(t.link),
            ]
        )
    return "\ufeff" + out.getvalue()


def render_text(tenders, country=AT):
    """The digest for the console (--dry-run)."""
    lines = []
    for t in tenders:
        capital = f" [{country.capital}]" if t.in_capital else ""
        lines.append(f"{t.score:>2}  {t.deadline or '-':<10}  {t.title}{capital} [{t.source}]")
        if t.summary:
            lines.append(f"    {t.summary}")
        if t.gonogo:
            lines.append(f"    Go/no-go: {t.gonogo['verdict']} - {t.gonogo.get('reason', '')}")
        details = [f"Roles: {', '.join(t.roles)}"] if t.roles else []
        details += [f"Tech: {', '.join(t.technologies)}"] if t.technologies else []
        if details:
            lines.append(f"    {' | '.join(details)}")
        lines.append(f"    {t.buyer} | {money(t) or 'no value'} | {t.link}")
    return "\n".join(lines)


def draft_with_outlook(to, subject_text, body, attachment=None):
    """Save an HTML email in Outlook's Drafts folder - not sent. Outlook
    (classic) uses the account already signed in; no password here.
    `attachment` is a path or a list of paths."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        mail = outlook.CreateItem(0)  # olMailItem
        if to:
            mail.To = to
        mail.Subject = subject_text
        mail.HTMLBody = body
        for path in attachment if isinstance(attachment, (list, tuple)) else [attachment] if attachment else []:
            mail.Attachments.Add(str(path))
        mail.Save()  # a saved, unsent mail goes to Drafts
    finally:
        pythoncom.CoUninitialize()


# --- a run ------------------------------------------------------------------------


def run(
    today=None,
    lookback=None,
    dry_run=False,
    summaries=True,
    post=requests.post,
    sleep=time.sleep,
    draft=None,
    ask=None,
    collect=None,
    get=checked_get,
    log=print,
    country=AT,
):
    """Search, summarise, then draft the new tenders. Returns the exit code."""
    today = today or date.today()
    lookback = lookback or lookback_days(country)
    draft = draft or draft_with_outlook
    wanted = sources(country)
    seen = read_seen(country)
    words = keywords(country)
    tenders, numbers, ted = [], set(), []

    def add(tender):
        keys = seen_keys(tender)
        if not tender.number or numbers.intersection(keys) or (not dry_run and any(key in seen for key in keys)):
            return
        numbers.update(keys)
        tenders.append(score(tender, words))

    if "ted" in wanted:
        try:
            notices = search(build_query(lookback, country=country), post=post, sleep=sleep, log=log)
        except SearchError as error:
            log(f"ERROR: {error} - no draft was made.")
            return 1
        ted = [to_tender(notice, country) for notice in notices]
        for tender in ted:
            add(tender)
        log(f"TED: {len(notices)} {'notice' if len(notices) == 1 else 'notices'} found, {len(tenders)} new.")
    if "national" in wanted:
        national = national_notices(lookback, today, collect, get, log, country)
        if national is not None:
            # against every TED notice found, not only the new ones: one drafted
            # earlier from TED must not come back from its national copy
            fresh = not_on_ted([national_tender(n, country) for n in national.tenders], ted)
            before = len(tenders)
            for tender in fresh:
                add(tender)
            expired, left = getattr(national, "expired", 0), getattr(national, "on_ted", 0)
            log(
                f"National: {national.sources - national.failed_sources} of {national.sources} sources read, "
                f"{len(national.tenders)} calls for tenders ({len(national.tenders) - len(fresh)} also on TED), "
                f"{len(tenders) - before} new"
                + (f", {expired} left out: their deadline had passed" if expired else "")
                + (f", {left} above-threshold left to TED" if left else "")
                + f"; {len(national.awards)} results."
            )
            if not dry_run:
                source = f"{country.code}-national"
                try:
                    leads_at_awards.keep(
                        [a for n in national.awards for a in leads_at_awards.from_national(n, source)],
                        today,
                        country.code,
                    )
                except OSError as error:
                    log(f"National results could not be kept for the award report: {error}")
    tenders = ordered(tenders)

    if tenders and summaries:
        from cases.webs import leads_at_gonogo, leads_at_summary

        ask = ask or default_ask(today)
        done = leads_at_summary.summarize(tenders, saved_value("leadsAT.model"), ask=ask, log=log)
        log(f"Summary: Claude summarised {done} of {len(tenders)}.")
        threshold = gonogo_score()
        chosen = [t for t in tenders if threshold and t.score >= threshold]
        if chosen:
            done = leads_at_gonogo.assess(chosen, saved_value("leadsAT.model"), ask=ask, get=get, log=log)
            rated = sum(1 for t in chosen if t.gonogo)
            log(f"Go/no-go: {rated} of {len(chosen)} rated ({done} new, the rest from earlier runs).")
    elif tenders:
        from cases.webs.leads_at_summary import fallback

        for tender in tenders:
            tender.summary = fallback(tender)

    if dry_run:
        if tenders:
            log(render_text(tenders, country))
        log("Dry run: no draft made, nothing remembered.")
        return 0
    if not tenders and not empty_draft(country):
        log("No new tenders - no draft (leadsAT.emptyDraft: off).")
        return 0
    # A leftover temporary CSV (a scanner holding it) must not count as a failed draft.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            if tenders:
                path = Path(folder) / f"leads-{country.code}-{today.isoformat()}.csv"
                path.write_text(render_csv(tenders, country), encoding="utf-8", newline="")
                draft(
                    recipients(country), subject(today, country), render_html(tenders, today, lookback, country), path
                )
            else:
                draft(recipients(country), subject(today, country), render_empty(today, lookback, country), None)
        except Exception as error:  # noqa: BLE001 - Outlook missing, closed, ...
            log(f"ERROR: the draft could not be made in Outlook: {error}")
            return 1
    count = f"{len(tenders)} {'tender' if len(tenders) == 1 else 'tenders'}"
    log(f"Draft '{subject(today, country)}' saved in Outlook's Drafts folder ({count}).")
    try:
        remember([key for t in tenders for key in seen_keys(t)], today, country)
    except OSError as error:
        log(
            f"ERROR: the draft was saved, but its tenders could not be remembered ({error}) - "
            "they may be in the next draft again."
        )
        return DRAFTED_NOT_REMEMBERED
    return 0


def default_ask(today):
    """Claude, within this month's leadsAT.aiMonthlyCapUsd."""
    from cases.webs import leads_at_ai

    return leads_at_ai.make_ask(ai_cap(), today)


def national_collector(country):
    """The national reader of `country`: data.gv.at (AT) or the Vestník (SK)."""
    if country.code == "SK":
        from cases.webs import leads_sk_vestnik

        return leads_sk_vestnik.collect
    from cases.webs import leads_at_national

    return leads_at_national.collect


def national_notices(lookback, today, collect, get, log, country=AT):
    """The national reader's result, or None when its catalogue can't be
    searched (logged; the TED part of the digest is made all the same)."""
    collect = collect or national_collector(country)
    try:
        return collect(lookback, cpv_codes(country), today=today, get=get, log=log)
    except (requests.RequestException, ValueError) as error:
        log(f"National sources skipped - {country.national} could not be searched: {error}")
        return None


def run_awards(today=None, dry_run=False, post=requests.post, sleep=time.sleep, draft=None, log=print, country=AT):
    """The weekly award report as an Outlook draft. Returns the exit code."""
    today = today or date.today()
    draft = draft or draft_with_outlook
    wanted = sources(country)
    awards = []
    if "ted" in wanted:
        try:
            notices = search(
                leads_at_awards.query(cpv_codes(country), country.ted),
                post=post,
                sleep=sleep,
                log=log,
                fields=leads_at_awards.FIELDS,
                max_pages=leads_at_awards.MAX_PAGES,
            )
        except SearchError as error:
            log(f"ERROR: {error} - no award report was made.")
            return 1
        for notice in notices:
            awards += leads_at_awards.from_ted(notice, in_language, NOTICE_URL, country.language)
        log(f"Awards: {len(notices)} TED result notices in the last 12 months.")
    if "national" in wanted:
        national = leads_at_awards.read_store(country.code)
        log(f"Awards: {len(national)} national results collected by the daily runs.")
        awards += national
    rows = leads_at_awards.top_winners(awards, today)
    title = leads_at_awards.subject(today, country.code)
    if dry_run:
        log(leads_at_awards.render_text(rows) or "No awards found.")
        log("Dry run: no award draft made.")
        return 0
    if not rows:
        log("No awards found - no award report.")
        return 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        top = Path(folder) / f"awards-{country.code}-top-{today.isoformat()}.csv"
        every = Path(folder) / f"awards-{country.code}-all-{today.isoformat()}.csv"
        try:
            top.write_text(leads_at_awards.render_top_csv(rows, cell), encoding="utf-8", newline="")
            every.write_text(leads_at_awards.render_all_csv(awards, cell), encoding="utf-8", newline="")
            body = leads_at_awards.render_html(rows, awards, today, country.code, country.adjective)
            draft(recipients(country), title, body, [top, every])
        except Exception as error:  # noqa: BLE001 - Outlook missing, closed, ...
            log(f"ERROR: the award draft could not be made in Outlook: {error}")
            return 1
    log(f"Draft '{title}' saved in Outlook's Drafts folder ({len(rows)} winners).")
    return 0


# --- the daily task's run ---------------------------------------------------------


def log_to_file(message, country=AT):
    """The scheduled run has no console: its messages go to a log file."""
    path = country.path(".log")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def last_run_path(country=AT):
    return country.path("-last-run.txt")


def last_run(country=AT):
    try:
        return date.fromisoformat(last_run_path(country).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def due(now, country=AT):
    """Not before leadsAT.time, and once a day."""
    try:
        start = day_time.fromisoformat(country.setting("time"))
    except (TypeError, ValueError):
        start = day_time(0)
    return now.time() >= start and last_run(country) != now.date()


def scheduled_run(now=None, log=None, awards=None, country=AT, **kwargs):
    """What the task runs (also on logon and unlock): one run a day, and
    the award report once a week. Returns the exit code; a run that made no
    draft is tried again next time - one that made it is not, even if
    remembering failed."""
    now = now or datetime.now()
    log = log or (lambda message: log_to_file(message, country))
    code = 0
    if due(now, country):
        record_usage(country.command)
        code = run(today=now.date(), log=log, country=country, **kwargs)
        if code in (0, DRAFTED_NOT_REMEMBERED):
            write_marker(last_run_path(country), now.date())
    if country.national and awards_due(now, country):
        report = (awards or run_awards)(today=now.date(), log=log, country=country)
        if report == 0:
            write_marker(awards_last_run_path(country), now.date())
        code = code or report
    return code


def write_marker(path, day_):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(day_.isoformat() + "\n", encoding="utf-8")


def awards_last_run_path(country=AT):
    return country.path("-awards-last-run.txt")


def awards_due(now, country=AT):
    """On or after leadsAT.awardsDay (leadsSK.awardsDay), once in each week
    (Monday to Sunday), and not before leadsAT.time (leadsSK.time)."""
    chosen = str(country.setting("awardsDay") or "off").strip().lower()
    if chosen not in leads_at_awards.WEEKDAYS:
        return False
    try:
        start = day_time.fromisoformat(country.setting("time"))
    except (TypeError, ValueError):
        start = day_time(0)
    if now.weekday() < leads_at_awards.WEEKDAYS.index(chosen) or now.time() < start:
        return False
    try:
        last = date.fromisoformat(awards_last_run_path(country).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True
    return last.isocalendar()[:2] != now.date().isocalendar()[:2]


def logged_scheduled_run(run_it=None, log=None, country=AT):
    """scheduled_run(), with any error written to the log (pythonw has no console)."""
    run_it = run_it or (lambda: scheduled_run(country=country))
    log = log or (lambda message: log_to_file(message, country))
    try:
        return run_it()
    except Exception:  # noqa: BLE001 - the log is the only place it can go
        log("Scheduled run stopped:\n" + traceback.format_exc().rstrip())
        return 1


def status(country=AT):
    print(f"Sources:    {', '.join(sorted(sources(country))) or '(none)'}")
    print(f"Query:      {build_query(lookback_days(country), country=country)}")
    print(f"Keywords:   {', '.join(keywords(country)) or '(none - every score is 0)'}")
    print(f"Recipients: {recipients(country) or '(none - fill them in on the draft)'}")
    drafted = sum(1 for key in read_seen(country) if not key.startswith(PROCEDURE))
    print(f"Remembered: {drafted} tenders already drafted ({seen_path(country)})")
    threshold = gonogo_score()
    print(f"Go/no-go:   {f'score {threshold} or more' if threshold else 'off'}")
    from cases.webs import leads_at_ai, leads_at_gonogo

    month = date.today().isoformat()[:7]
    print(f"Skills:     {leads_at_gonogo.skills_path()}{'' if leads_at_gonogo.read_skills() else ' (missing)'}")
    print(f"AI cost:    {leads_at_ai.spent(month):.2f} of {ai_cap()} USD this month")
    if country.national:
        kept = len(leads_at_awards.read_store(country.code))
        print(f"Awards:     {country.setting('awardsDay')} ({kept} national results kept)")
    if sys.platform == "win32":
        from cases.webs import leads_at_schedule

        print(leads_at_schedule.describe(country))


def main(argv=None):
    command(argv, AT, check=lambda: ensure_allowed("leadsAT"))


def command(argv, country, check):
    """The leadsAT / leadsSK command line; `check` is the command's own
    ensure_allowed (not called for the daily task's --run)."""
    what = f"TED and {country.national}" if country.national else "TED"
    parser = argparse.ArgumentParser(
        prog=country.command,
        description=f"New {country.adjective} IT tenders from {what}, as an Outlook draft with a CSV attached",
    )
    parser.add_argument("--lookback", type=int, metavar="DAYS", help="search the last DAYS days")
    group = parser.add_mutually_exclusive_group()
    parser.add_argument("--no-summary", action="store_true", help="no Claude calls - no summaries, no go/no-go")
    if country.national:
        parser.add_argument("--awards", action="store_true", help="the weekly award report instead of the tenders")
    group.add_argument("--dry-run", action="store_true", help="print the digest; no draft, nothing remembered")
    group.add_argument("--status", action="store_true", help="show the settings and the daily task")
    group.add_argument("--run", action="store_true", help=argparse.SUPPRESS)  # what the daily task runs
    args = parser.parse_args(argv)
    if args.lookback is not None and args.lookback < 1:
        parser.error("--lookback must be 1 or more")

    if args.run:  # no console here - nothing may prompt or print
        if not is_allowed(country.command):
            sys.exit(1)
        sys.exit(logged_scheduled_run(country=country))

    check()
    record_usage(country.command)
    if args.status:
        status(country)
        return
    if not args.dry_run and sys.platform != "win32":
        print(f"{country.command} makes the draft in Outlook, which needs Windows - use --dry-run elsewhere.")
        sys.exit(1)
    if getattr(args, "awards", False):
        sys.exit(run_awards(dry_run=args.dry_run, country=country))
    sys.exit(run(lookback=args.lookback, dry_run=args.dry_run, summaries=not args.no_summary, country=country))


if __name__ == "__main__":
    main()
