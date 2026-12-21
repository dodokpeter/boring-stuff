# The weekly award report of leadsAT and leadsSK (issues #165, #169): who
# won Austrian (Slovak) IT tenders in the last 12 months - TED's result
# notices plus the national results the daily runs collected - as the
# Outlook draft "Summary awards for AT YYYY-MM-DD" ("... for SK ..."), top
# winners by number of wins, with their total value and typical buyers, and
# two CSVs attached (top winners, every award).
#
# TED is searched afresh for 12 months each week. National results come
# from ~/.boring-stuff/leadsAT-awards.json (leadsSK-awards.json), where
# every daily run adds the ones it read (a national source lists far too
# many notices to re-read a year of them weekly); that file keeps 400 days.
#
# The same contract is often on TED and in a national source: it counts
# once, from TED - matched by its eForms procedure id, else by title and buyer.
#
# A TED notice with several winners (a framework agreement with partners)
# counts a win for each, but its value goes to nobody: TED doesn't say how
# it is split. A national result gives each winner its own tender's value.

import csv
import html
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta

from core.configuration.user_conf import config_directory, write_atomically

AWARDS_NAME = "leads{code}-awards.json"
AWARDS_DAYS = 400
WINDOW_DAYS = 365
TOP = 25
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")  # date.weekday() order
MAX_PAGES = 80  # of 100 result notices: a year of Austrian IT results fits
FIELDS = [
    "publication-number",
    "notice-title",
    "buyer-name",
    "winner-name",
    "total-value",
    "total-value-cur",
    "publication-date",
    "procedure-identifier",
]
# Placeholders some buyers publish instead of the winners' names.
ANONYMOUS = re.compile(r"rahmenvereinbarungspartner|^(los|lot)\s*\d+\s+partner|^partner\s*\d+$", re.IGNORECASE)
LEGAL_FORMS = re.compile(
    r"[\s,.]+(gmbh|ges\.?m\.?b\.?h|ag|kg|og|e\.?u|se|ltd|inc|sp\.? z o\.?o"
    r"|spol\.? s ?r\.? ?o|s\.? ?r\.? ?o|a\.? ?s)\.?$",  # Slovak: s. r. o., spol. s r.o., a. s.
    re.IGNORECASE,
)

CSV_TOP = ["Rank", "Winner", "Wins", "Total value (EUR)", "Typical buyers", "Last win", "Sources"]
CSV_ALL = ["Date", "Winner", "Value", "Currency", "Buyer", "Title", "Source", "Notice"]


@dataclass
class Award:
    date: str  # YYYY-MM-DD
    winner: str
    value: str  # "" when unknown or shared
    currency: str
    buyer: str
    title: str
    source: str  # "TED", "AT-national" or "SK-national"
    notice: str  # publication number or notice id
    link: str = ""
    procedure: str = ""  # eForms procedure (folder) id - the same on TED and national


def subject(today, code="AT"):
    return f"Summary awards for {code} {today.isoformat()}"


def query(cpv, country="AUT", days=WINDOW_DAYS):
    return (
        f"buyer-country IN ({country}) AND classification-cpv IN ({cpv}) AND form-type IN (result)"
        f" AND publication-date>=today(-{days})"
    )


def from_ted(notice, in_language, notice_url, language="deu"):
    """[Award] of a TED result notice: one per distinct named winner."""
    winners = [
        name
        for name in dict.fromkeys(split_names(in_language(notice.get("winner-name"), language, "eng")))
        if not ANONYMOUS.search(name)
    ]
    if not winners:
        return []
    value = notice.get("total-value")
    currency = notice.get("total-value-cur")
    currency = currency[0] if isinstance(currency, list) and currency else str(currency or "")
    shown = str(value) if isinstance(value, (int, float)) and len(winners) == 1 else ""
    number = str(notice.get("publication-number") or "")
    procedure = notice.get("procedure-identifier")
    procedure = procedure[0] if isinstance(procedure, list) and procedure else procedure
    return [
        Award(
            date=str(notice.get("publication-date") or "")[:10],
            winner=winner,
            value=shown,
            currency=currency if shown else "",
            buyer=main_buyer(in_language(notice.get("buyer-name"), language, "eng")),
            title=in_language(notice.get("notice-title"), language, "eng"),
            source="TED",
            notice=number,
            link=notice_url.format(number=number),
            procedure=str(procedure or ""),
        )
        for winner in winners
    ]


BUYER_CHARS = 80


def main_buyer(text):
    """The first real name of a buyer list ("." and the like are not one),
    shortened: joint procurements name dozens of buyers."""
    name = next((part for part in split_names(text) if sum(ch.isalpha() for ch in part) >= 3), "")
    return name if len(name) <= BUYER_CHARS else name[: BUYER_CHARS - 1].rstrip() + "…"


def split_names(text):
    return [part.strip() for part in text.split("; ") if part.strip()]


def from_national(notice, source="AT-national"):
    """[Award] of a national result notice (leads_at_eforms.parse, leads_sk_vestnik.parse_form)."""
    return [
        Award(
            date=notice["issued"],
            winner=winner,
            value=value,
            currency=currency,
            buyer=notice["buyer"],
            title=notice["title"],
            source=source,
            notice=notice["id"],
            link=notice.get("source_url") or notice.get("link", ""),
            procedure=notice.get("folder", ""),
        )
        for winner, value, currency in notice["winners"]
        if winner and not ANONYMOUS.search(winner)
    ]


# --- the national results the daily runs collected ------------------------------------


def store_path(code="AT"):
    return config_directory() / AWARDS_NAME.format(code=code)


def read_store(code="AT"):
    try:
        data = json.loads(store_path(code).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    awards = []
    for entry in data:
        try:
            awards.append(Award(**entry))
        except TypeError:
            continue
    return awards


def keep(awards, today, code="AT"):
    """Add national `awards` to the store (once each); older than 400 days go."""
    stored = read_store(code)
    known = {(a.notice, a.winner) for a in stored}
    stored += [a for a in awards if (a.notice, a.winner) not in known]
    oldest = (today - timedelta(days=AWARDS_DAYS)).isoformat()
    stored = [a for a in stored if a.date >= oldest]
    path = store_path(code)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps([a.__dict__ for a in stored], ensure_ascii=False, indent=0) + "\n")


# --- the report ---------------------------------------------------------------------


def winner_key(name):
    """'EBCONT group GmbH' and 'Ebcont Group GmbH.' are one winner."""
    name = " ".join(name.split()).strip(" ,.")
    return LEGAL_FORMS.sub("", name).lower()


def euros(award):
    if award.currency.upper() != "EUR" or not award.value:
        return 0.0
    try:
        return float(award.value)
    except ValueError:
        return 0.0


def contract_key(award):
    """Title and buyer, without case, spaces and punctuation."""
    return re.sub(r"\W+", "", f"{award.title}|{award.buyer}".lower())


def distinct(awards):
    """Each contract once: the same notice, the same eForms procedure, or a
    national copy with a TED award's title and buyer count once, from TED."""
    kept, notices, procedures, ted_contracts = [], set(), set(), set()
    for award in sorted(awards, key=lambda a: a.source != "TED"):  # TED first
        if (award.source, award.notice) in notices or (award.procedure and award.procedure in procedures):
            continue
        if award.source != "TED" and contract_key(award) in ted_contracts:
            continue
        notices.add((award.source, award.notice))
        if award.procedure:
            procedures.add(award.procedure)
        if award.source == "TED":
            ted_contracts.add(contract_key(award))
        kept.append(award)
    return kept


def top_winners(awards, today, top=TOP):
    """[(name, wins, EUR, [buyers], last win, sources)] of the last 12
    months, most wins first (then value). A notice counts once per winner."""
    since = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    groups = defaultdict(list)
    for award in awards:
        if award.date >= since:
            groups[winner_key(award.winner)].append(award)
    rows = []
    for won in groups.values():
        unique = distinct(won)
        name = Counter(a.winner for a in won).most_common(1)[0][0]
        buyers = [buyer for buyer, _ in Counter(a.buyer for a in unique if a.buyer).most_common(3)]
        rows.append(
            (
                name,
                len(unique),
                sum(euros(a) for a in unique),
                buyers,
                max(a.date for a in unique),
                sorted({a.source for a in unique}),
            )
        )
    rows.sort(key=lambda row: (-row[1], -row[2], row[0].lower()))
    return rows[:top]


def amount(value):
    return f"{value:,.0f}".replace(",", " ") if value else "-"


def render_html(rows, awards, today, code="AT", adjective="Austrian"):
    count = len({(a.source, a.notice) for a in awards})
    body = []
    for rank, (name, wins, value, buyers, last, sources) in enumerate(rows, 1):
        body.append(
            "<tr>"
            f"<td style='text-align:right'>{rank}</td>"
            f"<td>{html.escape(name)}</td>"
            f"<td style='text-align:center'>{wins}</td>"
            f"<td style='text-align:right;white-space:nowrap'>{amount(value)}</td>"
            f"<td>{html.escape('; '.join(buyers))}</td>"
            f"<td style='white-space:nowrap'>{html.escape(last)}</td>"
            f"<td>{html.escape(', '.join(sources))}</td>"
            "</tr>"
        )
    return (
        "<html><body style='font-family:Segoe UI, Arial, sans-serif; font-size:10pt'>"
        f"<h2>{html.escape(subject(today, code))}</h2>"
        f"<p>Top {len(rows)} winners of {count} {adjective} IT award {'notice' if count == 1 else 'notices'} "
        "from the last 12 months (TED results and national results), by number of wins. The value is in EUR; a notice "
        "with several winners counts for each of them, but its value for none. Every award is in the "
        "attached CSV.</p>"
        "<table border='1' cellspacing='0' cellpadding='4' style='border-collapse:collapse'>"
        "<tr><th>#</th><th>Winner</th><th>Wins</th><th>Value (EUR)</th><th>Typical buyers</th>"
        "<th>Last win</th><th>Source</th></tr>" + "".join(body) + "</table></body></html>"
    )


def render_top_csv(rows, cell):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_TOP)
    for rank, (name, wins, value, buyers, last, sources) in enumerate(rows, 1):
        writer.writerow(
            [
                rank,
                cell(name),
                wins,
                f"{value:.2f}" if value else "",
                cell("; ".join(buyers)),
                cell(last),
                ", ".join(sources),
            ]
        )
    return "\ufeff" + out.getvalue()


def render_all_csv(awards, cell):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_ALL)
    for a in sorted(awards, key=lambda a: (a.date, a.winner), reverse=True):
        writer.writerow(
            [
                cell(a.date),
                cell(a.winner),
                cell(a.value),
                cell(a.currency),
                cell(a.buyer),
                cell(a.title),
                cell(a.source),
                cell(a.link or a.notice),
            ]
        )
    return "\ufeff" + out.getvalue()


def render_text(rows):
    return "\n".join(
        f"{rank:>2}. {name} - {wins} {'win' if wins == 1 else 'wins'}, {amount(value)} EUR - {'; '.join(buyers)}"
        for rank, (name, wins, value, buyers, _last, _sources) in enumerate(rows, 1)
    )
