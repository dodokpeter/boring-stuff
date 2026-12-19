#! python3
# leadsAT - new public IT tenders in Austria (focus: Vienna) from TED, the
# EU's Tenders Electronic Daily, put into Outlook as a draft email with a
# CSV attached (issue #163).
#
# leadsAT                 search, then create the draft in Outlook (Drafts)
# leadsAT --lookback 30   search the last 30 days instead of leadsAT.lookbackDays
# leadsAT --dry-run       search and print the digest - no draft, nothing remembered
# leadsAT --no-summary    no Claude summaries (TED's own description instead)
# leadsAT --status        the settings and the daily task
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
# remembered in ~/.boring-stuff/leadsAT-seen.json and never shown again.
# When a page of results can't be fetched (after retries), nothing is
# drafted and nothing remembered: a half digest is never made.
#
# The daily run is a Windows scheduled task (boring-setup leadsAT); it
# writes to ~/.boring-stuff/leadsAT.log. No password or key is stored:
# TED needs none, and Outlook uses the account already signed in.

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
    "Deadline",
    "Title",
    "Summary",
    "Roles",
    "Technologies",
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

    @property
    def link(self):
        return NOTICE_URL.format(number=self.number)

    @property
    def vienna(self):
        return any(place.startswith(VIENNA_NUTS[0]) for place in self.places)


# --- settings -------------------------------------------------------------------


def cpv_codes():
    return " ".join(re.split(r"[\s,;]+", str(saved_value("leadsAT.cpv")).strip()))


def keywords():
    return [word.strip() for word in str(saved_value("leadsAT.keywords") or "").split(",") if word.strip()]


def recipients():
    return "; ".join(
        part.strip() for part in re.split(r"[;,]", str(saved_value("leadsAT.recipients") or "")) if part.strip()
    )


def lookback_days():
    return saved_value("leadsAT.lookbackDays")


def empty_draft():
    return str(saved_value("leadsAT.emptyDraft")).strip().lower() == "on"


def build_query(lookback, query=None, cpv=None):
    """The expert query sent to TED: leadsAT.query (with {cpv} filled in) OR
    the same CPV codes performed in Vienna, published in the last `lookback`
    days."""
    cpv = cpv if cpv is not None else cpv_codes()
    query = (query if query is not None else saved_value("leadsAT.query")).replace("{cpv}", cpv)
    vienna = (
        f"place-of-performance IN ({' '.join(VIENNA_NUTS)}) AND classification-cpv IN ({cpv})"
        " AND form-type IN (competition)"
    )
    return f"(({query}) OR ({vienna})) AND publication-date>=today(-{lookback})"


# --- TED --------------------------------------------------------------------------


def post_page(query, page, post=requests.post, sleep=time.sleep, log=print):
    """One page of results, retried with backoff on a network error, a rate
    limit (429) or a server error (5xx). Raises SearchError."""
    body = {"query": query, "fields": FIELDS, "limit": PAGE_SIZE, "page": page}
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


def search(query, post=requests.post, sleep=time.sleep, log=print):
    """Every notice the query finds, page by page. Raises SearchError -
    also when a later page fails, so a half list is never used."""
    notices, page = [], 1
    while True:
        data = post_page(query, page, post=post, sleep=sleep, log=log)
        notices.extend(data["notices"])
        total = data.get("totalNoticeCount")
        if not data["notices"] or (isinstance(total, int) and len(notices) >= total):
            return notices
        if page >= MAX_PAGES:
            raise SearchError(f"More than {MAX_PAGES * PAGE_SIZE} notices - narrow leadsAT.query or the lookback.")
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


def to_tender(notice):
    deadlines = sorted(
        day(d)
        for d in as_list(notice.get("deadline-receipt-tender-date-lot"))
        + as_list(notice.get("deadline-receipt-request-date-lot"))
    )
    value, currency = total_value(notice.get("estimated-value-lot"), notice.get("estimated-value-cur-lot"))
    procedure = str(notice.get("procedure-type") or "")
    return Tender(
        number=str(notice.get("publication-number") or ""),
        title=short_title(in_language(notice.get("notice-title"), "eng", "deu")),
        buyer=in_language(notice.get("buyer-name"), "eng", "deu"),
        cpv=as_list(notice.get("classification-cpv")),
        places=as_list(notice.get("place-of-performance")),
        value=value,
        currency=currency,
        deadline=deadlines[0] if deadlines else "",
        procedure=PROCEDURES.get(procedure, procedure),
        published=day(notice.get("publication-date") or ""),
        description=description(notice),
    )


def description(notice):
    """The procedure's description, then each lot's that says more."""
    parts = [in_language(notice.get("description-proc"), "eng", "deu")]
    for lot in as_list(lot_texts(notice.get("description-lot"))):
        if lot and not any(lot in part for part in parts):
            parts.append(lot)
    return " ".join(part for part in parts if part)


def lot_texts(value):
    """The lot descriptions in one language (English, else German, else any)."""
    if isinstance(value, dict):
        for language in ("eng", "deu", *value):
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


def seen_path():
    return config_directory() / SEEN_NAME


def read_seen():
    """{publication number: the day it was first drafted}."""
    try:
        data = json.loads(seen_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def remember(numbers, today):
    """Add `numbers` as drafted today; entries older than a year go."""
    seen = read_seen()
    for number in numbers:
        seen.setdefault(number, today.isoformat())
    oldest = (today - timedelta(days=SEEN_DAYS)).isoformat()
    seen = {number: when for number, when in seen.items() if when >= oldest}
    path = seen_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(seen, indent=1, sort_keys=True) + "\n")


# --- the digest -------------------------------------------------------------------


def subject(today):
    return f"Summary leads for AT {today.isoformat()}"


def money(tender):
    if not tender.value:
        return ""
    amount = float(tender.value)
    shown = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
    return f"{shown.replace(',', ' ')} {tender.currency}".strip()


def render_html(tenders, today, lookback):
    rows = []
    for tender in tenders:
        flags = " <b>(Vienna)</b>" if tender.vienna else ""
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
        f"<h2>{html.escape(subject(today))}</h2>"
        f"<p>{count} new {'tender' if count == 1 else 'tenders'} on TED from the last {lookback} "
        f"{'day' if lookback == 1 else 'days'}, by score (keywords in the title), then deadline. "
        "The full list is in the attached CSV.</p>"
        "<table border='1' cellspacing='0' cellpadding='4' style='border-collapse:collapse'>"
        "<tr><th>Score</th><th>Tender</th><th>Summary</th><th>Buyer</th><th>Deadline</th><th>Value</th></tr>"
        + "".join(rows)
        + "</table></body></html>"
    )


def summary_html(tender):
    lines = [html.escape(tender.summary)] if tender.summary else []
    if tender.roles:
        lines.append(f"<small><b>Roles:</b> {html.escape(', '.join(tender.roles))}</small>")
    if tender.technologies:
        lines.append(f"<small><b>Tech:</b> {html.escape(', '.join(tender.technologies))}</small>")
    return "<br>".join(lines) or "-"


def render_empty(today, lookback):
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        f"<p>No new tenders on TED in the last {lookback} {'day' if lookback == 1 else 'days'}.</p>"
        "</body></html>"
    )


FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(text):
    """Text from a notice, safe in a spreadsheet: a value that starts like a
    formula (=, +, -, @) gets a ' in front, so Excel shows it as text."""
    text = str(text)
    return "'" + text if text.startswith(FORMULA_START) else text


def render_csv(tenders):
    """The tenders as CSV for Excel: ';' between columns, UTF-8 with BOM."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for t in tenders:
        writer.writerow(
            [
                t.score,
                "yes" if t.vienna else "",
                t.deadline,
                cell(t.title),
                cell(t.summary),
                cell(", ".join(t.roles)),
                cell(", ".join(t.technologies)),
                cell(t.buyer),
                t.value,
                cell(t.currency),
                cell(t.procedure),
                " ".join(t.cpv),
                cell(" ".join(t.places)),
                t.published,
                t.number,
                t.link,
            ]
        )
    return "\ufeff" + out.getvalue()


def render_text(tenders):
    """The digest for the console (--dry-run)."""
    lines = []
    for t in tenders:
        vienna = " [Vienna]" if t.vienna else ""
        lines.append(f"{t.score:>2}  {t.deadline or '-':<10}  {t.title}{vienna}")
        if t.summary:
            lines.append(f"    {t.summary}")
        details = [f"Roles: {', '.join(t.roles)}"] if t.roles else []
        details += [f"Tech: {', '.join(t.technologies)}"] if t.technologies else []
        if details:
            lines.append(f"    {' | '.join(details)}")
        lines.append(f"    {t.buyer} | {money(t) or 'no value'} | {t.link}")
    return "\n".join(lines)


def draft_with_outlook(to, subject_text, body, attachment=None):
    """Save an HTML email in Outlook's Drafts folder - not sent. Outlook
    (classic) uses the account already signed in; no password here."""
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
        if attachment:
            mail.Attachments.Add(str(attachment))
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
    log=print,
):
    """Search, summarise, then draft the new tenders. Returns the exit code."""
    today = today or date.today()
    lookback = lookback or lookback_days()
    draft = draft or draft_with_outlook
    try:
        notices = search(build_query(lookback), post=post, sleep=sleep, log=log)
    except SearchError as error:
        log(f"ERROR: {error} - no draft was made.")
        return 1
    seen = read_seen()
    words = keywords()
    tenders, numbers = [], set()
    for notice in notices:
        tender = to_tender(notice)
        if not tender.number or tender.number in numbers or (tender.number in seen and not dry_run):
            continue
        numbers.add(tender.number)
        tenders.append(score(tender, words))
    tenders = ordered(tenders)
    log(f"TED: {len(notices)} {'notice' if len(notices) == 1 else 'notices'} found, {len(tenders)} new.")
    if tenders and summaries:
        from cases.webs import leads_at_summary

        options = {"ask": ask} if ask else {}
        done = leads_at_summary.summarize(tenders, saved_value("leadsAT.model"), log=log, **options)
        log(f"Summary: Claude summarised {done} of {len(tenders)}.")
    elif tenders:
        from cases.webs.leads_at_summary import fallback

        for tender in tenders:
            tender.summary = fallback(tender)

    if dry_run:
        if tenders:
            log(render_text(tenders))
        log("Dry run: no draft made, nothing remembered.")
        return 0
    if not tenders and not empty_draft():
        log("No new tenders - no draft (leadsAT.emptyDraft: off).")
        return 0
    # A leftover temporary CSV (a scanner holding it) must not count as a failed draft.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            if tenders:
                path = Path(folder) / f"leads-AT-{today.isoformat()}.csv"
                path.write_text(render_csv(tenders), encoding="utf-8", newline="")
                draft(recipients(), subject(today), render_html(tenders, today, lookback), path)
            else:
                draft(recipients(), subject(today), render_empty(today, lookback), None)
        except Exception as error:  # noqa: BLE001 - Outlook missing, closed, ...
            log(f"ERROR: the draft could not be made in Outlook: {error}")
            return 1
    count = f"{len(tenders)} {'tender' if len(tenders) == 1 else 'tenders'}"
    log(f"Draft '{subject(today)}' saved in Outlook's Drafts folder ({count}).")
    try:
        remember([t.number for t in tenders], today)
    except OSError as error:
        log(
            f"ERROR: the draft was saved, but its tenders could not be remembered ({error}) - "
            "they may be in the next draft again."
        )
        return DRAFTED_NOT_REMEMBERED
    return 0


# --- the daily task's run ---------------------------------------------------------


def log_to_file(message):
    """The scheduled run has no console: its messages go to a log file."""
    path = config_directory() / LOG_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def last_run_path():
    return config_directory() / LAST_RUN_NAME


def last_run():
    try:
        return date.fromisoformat(last_run_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def due(now):
    """Not before leadsAT.time, and once a day."""
    try:
        start = day_time.fromisoformat(saved_value("leadsAT.time"))
    except (TypeError, ValueError):
        start = day_time(0)
    return now.time() >= start and last_run() != now.date()


def scheduled_run(now=None, log=None, **kwargs):
    """What the task runs (also on logon and unlock): one run a day.
    Returns the exit code; a run that made no draft is tried again next
    time - one that made it is not, even if remembering failed."""
    now = now or datetime.now()
    log = log or log_to_file
    if not due(now):
        return 0
    record_usage(COMMAND)
    code = run(today=now.date(), log=log, **kwargs)
    if code in (0, DRAFTED_NOT_REMEMBERED):
        path = last_run_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(now.date().isoformat() + "\n", encoding="utf-8")
    return code


def logged_scheduled_run(run_it=None, log=None):
    """scheduled_run(), with any error written to the log (pythonw has no console)."""
    run_it = run_it or scheduled_run
    log = log or log_to_file
    try:
        return run_it()
    except Exception:  # noqa: BLE001 - the log is the only place it can go
        log("Scheduled run stopped:\n" + traceback.format_exc().rstrip())
        return 1


def status():
    print(f"Query:      {build_query(lookback_days())}")
    print(f"Keywords:   {', '.join(keywords()) or '(none - every score is 0)'}")
    print(f"Recipients: {recipients() or '(none - fill them in on the draft)'}")
    print(f"Remembered: {len(read_seen())} tenders already drafted ({seen_path()})")
    if sys.platform == "win32":
        from cases.webs import leads_at_schedule

        print(leads_at_schedule.describe())


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="New Austrian IT tenders from TED, as an Outlook draft with a CSV attached"
    )
    parser.add_argument("--lookback", type=int, metavar="DAYS", help="search the last DAYS days")
    group = parser.add_mutually_exclusive_group()
    parser.add_argument("--no-summary", action="store_true", help="no Claude summaries - TED's description instead")
    group.add_argument("--dry-run", action="store_true", help="print the digest; no draft, nothing remembered")
    group.add_argument("--status", action="store_true", help="show the settings and the daily task")
    group.add_argument("--run", action="store_true", help=argparse.SUPPRESS)  # what the daily task runs
    args = parser.parse_args(argv)
    if args.lookback is not None and args.lookback < 1:
        parser.error("--lookback must be 1 or more")

    if args.run:  # no console here - nothing may prompt or print
        if not is_allowed(COMMAND):
            sys.exit(1)
        sys.exit(logged_scheduled_run())

    ensure_allowed("leadsAT")
    record_usage(COMMAND)
    if args.status:
        status()
        return
    if not args.dry_run and sys.platform != "win32":
        print("leadsAT makes the draft in Outlook, which needs Windows - use --dry-run elsewhere.")
        sys.exit(1)
    sys.exit(run(lookback=args.lookback, dry_run=args.dry_run, summaries=not args.no_summary))


if __name__ == "__main__":
    main()
