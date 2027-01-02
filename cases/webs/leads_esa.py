#! python3
# leadsESA - open ESA tenders and calls for proposals that fit an IT
# consulting company, as their own Outlook draft "Summary leads for ESA
# YYYY-MM-DD" with a CSV attached (issue #170). ESA publishes on esa-star
# Publication, not on TED; its public list is read without a login.
#
# leadsESA                 read the list, then create the draft in Outlook (Drafts)
# leadsESA --dry-run       print the digest - no draft, nothing remembered
# leadsESA --no-summary    no Claude calls (ESA's own description, no go/no-go)
# leadsESA --status        the settings and the daily task
#
# Kept: issued open competitions and calls for proposals whose closing date
# is still ahead, open to one of leadsESA.countries (default AT, SK) - an
# item without a country list is kept and marked "not stated" - and with at
# least leadsESA.minScore keywords in the title or description (ESA has no
# CPV codes). An item already drafted (by its TA number) is left out.
#
# The list comes from the JSON interface esa-star's own web page loads. It is
# not documented and can change: an answer in an unexpected shape stops the
# run with a clear message and makes no draft. Tender documents need an
# esa-star login, so the summary and go/no-go use the public description
# only. The Claude model, go/no-go score, skills matrix and the monthly AI
# cost cap are leadsAT's - the cap counts every leads command's calls.
#
# Settings are leadsESA.* (keywords, countries, minScore, recipients,
# emptyDraft, time). State: ~/.boring-stuff/leadsESA-seen.json, log
# leadsESA.log, daily task boring-setup leadsESA.

import argparse
import csv
import html
import io
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import requests

from cases.vocab.vocabulary import saved_value
from cases.webs import leads_at
from cases.webs.leads_at import Country, Tender, cell
from cases.webs.leads_at_national import checked_get
from core.policy import ensure_allowed, is_allowed
from core.stats import record_usage

SITE = "https://esastar-publication-ext.sso.esa.int"
LIST_URL = SITE + "/api/tenderAction/filter/{take}/{offset}?s=2&tType={kind}"  # s=2: issued
COUNTRIES_URL = SITE + "/api/app/countries"
DETAIL_URL = SITE + "/ESATenderActions/details/{id}"
KINDS = {5: "Open competition", 7: "Call for proposals"}
PLURALS = {5: "open competitions", 7: "calls for proposals"}
TAKE = 50  # the most the interface gives per page
MAX_PAGES = 20  # 1,000 items of a kind: far more than ESA has open
TRIES = 3
TIMEOUT = 60
HEADERS = {"User-Agent": "boring-stuff-leadsESA (public ESA tender list)"}
NOT_STATED = "not stated"

ESA = Country("ESA", "ESA", ted="", capital="", capital_nuts=(), language="eng")

CSV_COLUMNS = [
    "Score",
    "Type",
    "Deadline",
    "Title",
    "Summary",
    "Roles",
    "Technologies",
    "Go/no-go",
    "Go/no-go reason",
    "Eligible countries",
    "Keywords",
    "Published",
    "TA number",
    "Link",
]


class InterfaceError(Exception):
    """esa-star couldn't be read, or answered in an unexpected shape."""


@dataclass
class EsaItem(Tender):
    eligible: str = ""  # "AT, SK" (the configured countries it is open to) or NOT_STATED


# --- settings -------------------------------------------------------------------


def countries():
    """The ISO codes in leadsESA.countries: ["AT", "SK"]."""
    return [code.upper() for code in re.split(r"[\s,;]+", str(ESA.setting("countries") or "")) if code]


def min_score():
    try:
        return max(int(ESA.setting("minScore")), 0)
    except (TypeError, ValueError):
        return 1


# --- reading esa-star -------------------------------------------------------------


def get_json(url, get, sleep, log):
    """The JSON at `url`; a failed request is tried TRIES times."""
    for attempt in range(1, TRIES + 1):
        try:
            response = get(url, headers=HEADERS, timeout=TIMEOUT)
            if response.status_code == 200:
                return response.json()
            problem = f"HTTP {response.status_code}"
        except requests.RequestException as error:
            problem = str(error) or type(error).__name__
        except ValueError:
            raise InterfaceError(f"esa-star answered {url} with something that is not JSON") from None
        if attempt < TRIES:
            log(f"esa-star: {problem} - trying again ({attempt}/{TRIES - 1}).")
            sleep(5 * attempt)
    raise InterfaceError(f"esa-star could not be read ({problem})")


def country_ids(codes, get=checked_get, sleep=time.sleep, log=print):
    """{esa-star country id: ISO code} for `codes`."""
    data = get_json(COUNTRIES_URL, get, sleep, log)
    if not isinstance(data, list) or not all(isinstance(c, dict) and "id" in c and "code" in c for c in data):
        raise InterfaceError("esa-star's country list has changed shape")
    found = {c["id"]: str(c["code"]).upper() for c in data if str(c["code"]).upper() in codes}
    missing = sorted(set(codes) - set(found.values()))
    if missing:
        raise InterfaceError(f"esa-star knows no country {', '.join(missing)} (leadsESA.countries)")
    return found


REQUIRED = ("tanumber", "id", "title", "closingDate")


def fetch(kind, get=checked_get, sleep=time.sleep, log=print):
    """Every issued item of `kind` (5 open competitions, 7 calls for proposals)."""
    items = []
    for _ in range(MAX_PAGES):
        data = get_json(LIST_URL.format(take=TAKE, offset=len(items), kind=kind), get, sleep, log)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("items"), list)
            or not isinstance(data.get("total"), int)
        ):
            raise InterfaceError("esa-star's tender list has changed shape (no items or total)")
        for item in data["items"]:
            if not isinstance(item, dict) or any(key not in item for key in REQUIRED):
                raise InterfaceError(
                    f"esa-star's tender list has changed shape (an item without {', '.join(REQUIRED)})"
                )
        items += data["items"]
        if not data["items"] or len(items) >= data["total"]:
            return items
    raise InterfaceError(f"esa-star lists more than {len(items)} items of type {kind} - not all could be read")


def clean(text):
    return " ".join(str(text or "").split())


def to_item(raw, kind, ids):
    """An EsaItem; `ids` maps the wanted countries' esa-star ids to codes."""
    listed = [c.get("id") for c in raw.get("countries") or [] if isinstance(c, dict)]
    open_to = [ids[i] for i in listed if i in ids]
    return EsaItem(
        number=clean(raw["tanumber"]),
        title=clean(raw["title"]),
        buyer="ESA",
        cpv=[],
        places=[],
        value="",
        currency="",
        deadline=str(raw["closingDate"] or "")[:10],
        procedure=KINDS[kind],
        published=str(raw.get("firstPublicationDate") or "")[:10],
        description=clean(raw.get("description")),
        source="ESA",
        url=DETAIL_URL.format(id=raw["id"]),
        capital_nuts=(),
        eligible=", ".join(sorted(set(open_to), key=open_to.index)) if listed else NOT_STATED,
    )


def still_open(raw, now):
    """Not cancelled or archived, and its closing time is still ahead."""
    if raw.get("isCancelled") or raw.get("isArchived"):
        return False
    try:
        closing = datetime.fromisoformat(str(raw["closingDate"]))
    except ValueError:
        return False
    if closing.tzinfo is not None:
        closing = closing.astimezone().replace(tzinfo=None)  # local time, like `now`
    return closing > now


def score(item, words):
    """How many of `words` the title or description has, as whole words in any case."""
    text = f"{item.title} {item.description}"
    item.matched = [word for word in words if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE)]
    item.score = len(item.matched)
    return item


def collect(now, get=checked_get, sleep=time.sleep, log=print):
    """The open items for the configured countries, scored - not yet
    filtered by score or by what was drafted. Raises InterfaceError."""
    ids = country_ids(countries(), get=get, sleep=sleep, log=log)
    words = leads_at.keywords(ESA)
    found = []
    for kind in KINDS:
        raw = fetch(kind, get=get, sleep=sleep, log=log)
        try:
            kept = [to_item(r, kind, ids) for r in raw if still_open(r, now)]
        except (TypeError, KeyError, AttributeError) as error:
            raise InterfaceError(f"esa-star's tender list has changed shape ({error})") from None
        kept = [score(item, words) for item in kept if item.eligible]  # "" - not open to any of them
        log(f"ESA: {len(raw)} {PLURALS[kind]} issued, {len(kept)} open to {', '.join(countries())}.")
        found += kept
    return found


# --- the digest -------------------------------------------------------------------


def render_html(items, today):
    rows = []
    for item in items:
        matched = f"<br><small>{html.escape(', '.join(item.matched))}</small>" if item.matched else ""
        rows.append(
            "<tr>"
            f"<td style='text-align:center'>{item.score}{matched}</td>"
            f"<td><a href='{html.escape(item.link)}'>{html.escape(item.title or item.number)}</a>"
            f"<br><small>{html.escape(item.procedure)} · {html.escape(item.number)}</small></td>"
            f"<td>{leads_at.summary_html(item)}</td>"
            f"<td>{html.escape(item.eligible)}</td>"
            f"<td style='white-space:nowrap'>{html.escape(item.deadline or '-')}</td>"
            "</tr>"
        )
    count = len(items)
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        f"<h2>{html.escape(leads_at.subject(today, ESA))}</h2>"
        f"<p>{count} new open ESA {'item' if count == 1 else 'items'} (open competitions and calls for "
        f"proposals on esa-star) open to {html.escape(', '.join(countries()))}, by score (keywords in the title "
        "or description), then deadline. The full list is in the attached CSV.</p>"
        + leads_at.keywords_html(ESA)
        + "<table border='1' cellspacing='0' cellpadding='4' style='border-collapse:collapse'>"
        "<tr><th>Score</th><th>Tender</th><th>Summary</th><th>Eligible</th><th>Deadline</th></tr>"
        + "".join(rows)
        + "</table></body></html>"
    )


def render_empty():
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        "<p>No new open ESA tenders or calls for proposals match the keywords.</p>"
        + leads_at.keywords_html(ESA)
        + "</body></html>"
    )


def render_csv(items):
    """The items as CSV for Excel: ';' between columns, UTF-8 with BOM."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for t in items:
        writer.writerow(
            [
                t.score,
                cell(t.procedure),
                cell(t.deadline),
                cell(t.title),
                cell(t.summary),
                cell(", ".join(t.roles)),
                cell(", ".join(t.technologies)),
                (t.gonogo or {}).get("verdict", ""),
                cell((t.gonogo or {}).get("reason", "")),
                cell(t.eligible),
                cell(", ".join(t.matched)),
                cell(t.published),
                cell(t.number),
                cell(t.link),
            ]
        )
    return "\ufeff" + out.getvalue()


def render_text(items):
    """The digest for the console (--dry-run)."""
    lines = []
    for t in items:
        lines.append(f"{t.score:>2}  {t.deadline or '-':<10}  {t.title} [{t.procedure}; {t.eligible}]")
        if t.summary:
            lines.append(f"    {t.summary}")
        if t.gonogo:
            lines.append(f"    Go/no-go: {t.gonogo['verdict']} - {t.gonogo.get('reason', '')}")
        lines.append(f"    {', '.join(t.matched)} | {t.number} | {t.link}")
    return "\n".join(lines)


# --- a run ------------------------------------------------------------------------


def run(
    today=None,
    now=None,
    dry_run=False,
    summaries=True,
    get=checked_get,
    sleep=time.sleep,
    draft=None,
    ask=None,
    log=print,
):
    """Read esa-star, summarise, then draft the new items. Returns the exit code."""
    now = now or datetime.now()
    today = today or now.date()
    draft = draft or leads_at.draft_with_outlook
    try:
        found = collect(now, get=get, sleep=sleep, log=log)
    except InterfaceError as error:
        log(f"ERROR: {error} - no draft was made.")
        return 1
    seen = leads_at.read_seen(ESA)
    least = min_score()
    items, numbers = [], set()
    for item in found:
        if not item.number:
            log(f"ESA: left out an item without a TA number ({item.title or item.url}).")
            continue
        if item.score < least or item.number in numbers or (not dry_run and item.number in seen):
            continue
        numbers.add(item.number)
        items.append(item)
    items = leads_at.ordered(items)
    log(f"ESA: {len(items)} new with a score of {least} or more.")

    if items and summaries:
        from cases.webs import leads_at_gonogo, leads_at_summary

        ask = ask or leads_at.default_ask(today)
        done = leads_at_summary.summarize(items, saved_value("leadsAT.model"), ask=ask, log=log)
        log(f"Summary: Claude summarised {done} of {len(items)}.")
        threshold = leads_at.gonogo_score()
        chosen = [t for t in items if threshold and t.score >= threshold]
        if chosen:
            # no documents: esa-star's need a login - the description is all Claude gets
            leads_at_gonogo.assess(chosen, saved_value("leadsAT.model"), ask=ask, get=get, log=log)
            log(f"Go/no-go: {sum(1 for t in chosen if t.gonogo)} of {len(chosen)} rated.")
    elif items:
        from cases.webs.leads_at_summary import fallback

        for item in items:
            item.summary = fallback(item)

    if dry_run:
        if items:
            log(render_text(items))
        log("Dry run: no draft made, nothing remembered.")
        return 0
    if not items and not leads_at.empty_draft(ESA):
        log("No new ESA items - no draft (leadsESA.emptyDraft: off).")
        return 0
    title = leads_at.subject(today, ESA)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            if items:
                path = Path(folder) / f"leads-ESA-{today.isoformat()}.csv"
                path.write_text(render_csv(items), encoding="utf-8", newline="")
                draft(leads_at.recipients(ESA), title, render_html(items, today), path)
            else:
                draft(leads_at.recipients(ESA), title, render_empty(), None)
        except Exception as error:  # noqa: BLE001 - Outlook missing, closed, ...
            log(f"ERROR: the draft could not be made in Outlook: {error}")
            return 1
    log(f"Draft '{title}' saved in Outlook's Drafts folder ({len(items)} {'item' if len(items) == 1 else 'items'}).")
    try:
        leads_at.remember([t.number for t in items], today, ESA)
    except OSError as error:
        log(
            f"ERROR: the draft was saved, but its items could not be remembered ({error}) - "
            "they may be in the next draft again."
        )
        return leads_at.DRAFTED_NOT_REMEMBERED
    return 0


def scheduled_run(now=None, log=None, **kwargs):
    """What the daily task runs (also on logon and unlock): one run a day,
    not before leadsESA.time. A run that made no draft is tried again next time."""
    now = now or datetime.now()
    log = log or (lambda message: leads_at.log_to_file(message, ESA))
    if not leads_at.due(now, ESA):
        return 0
    record_usage(ESA.command)
    code = run(today=now.date(), now=now, log=log, **kwargs)
    if code in (0, leads_at.DRAFTED_NOT_REMEMBERED):
        leads_at.write_marker(leads_at.last_run_path(ESA), now.date())
    return code


def status():
    print(f"Source:     esa-star Publication ({', '.join(KINDS.values()).lower()})")
    print(f"Countries:  {', '.join(countries()) or '(none)'}")
    print(f"Keywords:   {', '.join(leads_at.keywords(ESA)) or '(none - every score is 0)'}")
    print(f"Min score:  {min_score()}")
    print(f"Recipients: {leads_at.recipients(ESA) or '(none - fill them in on the draft)'}")
    print(f"Remembered: {len(leads_at.read_seen(ESA))} items already drafted ({leads_at.seen_path(ESA)})")
    threshold = leads_at.gonogo_score()
    print(f"Go/no-go:   {f'score {threshold} or more' if threshold else 'off'} (from the public description)")
    from cases.webs import leads_at_ai

    print(f"AI cost:    {leads_at_ai.spent(date.today().isoformat()[:7]):.2f} of {leads_at.ai_cap()} USD this month")
    if sys.platform == "win32":
        from cases.webs import leads_at_schedule

        print(leads_at_schedule.describe(ESA))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="leadsESA",
        description="Open ESA tenders and calls for proposals (esa-star), as an Outlook draft with a CSV attached",
    )
    parser.add_argument("--no-summary", action="store_true", help="no Claude calls - no summaries, no go/no-go")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="print the digest; no draft, nothing remembered")
    group.add_argument("--status", action="store_true", help="show the settings and the daily task")
    group.add_argument("--run", action="store_true", help=argparse.SUPPRESS)  # what the daily task runs
    args = parser.parse_args(argv)

    if args.run:  # no console here - nothing may prompt or print
        if not is_allowed(ESA.command):
            sys.exit(1)
        sys.exit(leads_at.logged_scheduled_run(run_it=scheduled_run, country=ESA))

    ensure_allowed("leadsESA")
    record_usage(ESA.command)
    if args.status:
        status()
        return
    if not args.dry_run and sys.platform != "win32":
        print("leadsESA makes the draft in Outlook, which needs Windows - use --dry-run elsewhere.")
        sys.exit(1)
    sys.exit(run(dry_run=args.dry_run, summaries=not args.no_summary))


if __name__ == "__main__":
    main()
