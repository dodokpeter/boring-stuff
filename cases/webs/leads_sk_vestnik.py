# National Slovak notices for leadsSK (issue #169): the Vestník verejného
# obstarávania (the Public Procurement Bulletin of ÚVO). ÚVO publishes each
# issue as open data (CC BY 4.0) on data.slovensko.sk: one JSON file per
# issue, a list of forms whose fields are eForms business terms (BT-21
# title, BT-262 CPV, BT-131 deadline, ...).
#
# Every run asks the catalogue's SPARQL endpoint which issues it published
# in the lookback window, then reads each issue once: what an issue held
# for leadsSK's CPV codes is kept in ~/.boring-stuff/leadsSK-vestnik-
# cache.json (an issue never changes). An issue that can't be read is
# logged and skipped - it never stops the run - and is tried again next run.
#
# Above-threshold notices (eForms subtypes, legal basis 2014/24/EU and the
# like) are on TED too, with the same procedure id, so their calls for
# tenders are left to TED (TED's own copy is searched by leadsSK); their
# results are kept for the award report, which counts a contract once. The
# national-only forms are the below-threshold PF-SUTAZ-1 (call for tenders)
# and PF-VYSLEDOK-1 (result). The catalogue
# gets an issue 0-7 days after ÚVO publishes it, so a call whose deadline
# has passed by then is left out (and counted in the log).

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import requests

from cases.webs.leads_at_national import checked_get, public_get
from core.configuration.user_conf import config_directory, write_atomically

SPARQL_URL = "https://data.slovensko.sk/api/sparql"
DOWNLOAD_PREFIX = "https://data.slovensko.sk/download?id="
PUBLISHER = "https://data.gov.sk/id/legal-subject/31797903"  # Úrad pre verejné obstarávanie
NOTICE_URL = "https://www.uvo.gov.sk/vestnik-a-registre/vestnik/oznamenie/detail/{id}"
TIMEOUT = 120  # an issue is 5-15 MB
MAX_BYTES = 60 * 1024 * 1024  # an issue bigger than this is not a Vestník issue
ISSUE_SECONDS = 600  # the longest one issue may take to download
CACHE_NAME = "leadsSK-vestnik-cache.json"
CACHE_DAYS = 120
CACHE_VERSION = 1
MAX_ISSUES = 120  # half a year of issues: far more than a lookback brings
HEADERS = {"User-Agent": "boring-stuff-leadsSK (open data reader)"}
KINDS = {"competition": "tender", "result": "award"}  # BT-03-notice
TITLE = re.compile(r"^Vestn.k (\d+)/(\d{4})$")


@dataclass
class National:
    tenders: list = field(default_factory=list)  # notice dicts, kind "tender"
    awards: list = field(default_factory=list)  # notice dicts, kind "award"
    sources: int = 0  # issues
    failed_sources: int = 0
    expired: int = 0  # calls whose deadline had passed
    on_ted: int = 0  # above-threshold calls, left to TED


# --- the catalogue ------------------------------------------------------------------


def issues_query(since):
    return (
        "PREFIX dct: <http://purl.org/dc/terms/> PREFIX dcat: <http://www.w3.org/ns/dcat#> "
        "SELECT ?title ?issued ?url WHERE { ?set a dcat:Dataset ; dct:title ?title ; dct:issued ?issued ; "
        f"dct:publisher <{PUBLISHER}> ; dcat:distribution ?d . ?d dcat:downloadURL ?url . "
        f'FILTER(?issued >= "{since}T00:00:00Z"^^<http://www.w3.org/2001/XMLSchema#dateTime>) }} '
        # newest first, so that LIMIT drops the oldest issues of a long lookback
        f"ORDER BY DESC(?issued) LIMIT {MAX_ISSUES * 2}"
    )


def find_issues(since, get=checked_get):
    """[(name "253/2026", download URL)] of the issues the catalogue published
    on or after `since`, oldest first. Raises requests.RequestException or
    ValueError when the catalogue can't be asked."""
    response = get(
        SPARQL_URL,
        params={"query": issues_query(since.isoformat())},
        headers={**HEADERS, "Accept": "application/sparql-results+json"},
        timeout=60,
    )
    response.raise_for_status()
    try:
        rows = response.json()["results"]["bindings"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("the catalogue's answer is not a SPARQL result") from None
    found = {}
    for row in rows if isinstance(rows, list) else []:
        try:
            title, url = row["title"]["value"].strip(), row["url"]["value"].strip()
        except (KeyError, TypeError, AttributeError):
            continue
        match = TITLE.match(title)
        # only the catalogue's own download address: never a URL a dataset could point anywhere
        if match and url.startswith(DOWNLOAD_PREFIX) and re.fullmatch(r"[\w-]+", url[len(DOWNLOAD_PREFIX) :]):
            found.setdefault(f"{match.group(1)}/{match.group(2)}", url)
    return list(found.items())[:MAX_ISSUES][::-1]


# --- an issue -----------------------------------------------------------------------


def read_issue(data):
    """(issue date, [form dicts with "_id"]) of an issue file. Raises
    ValueError when it isn't one. Items that aren't JSON forms (ÚVO also
    lists review proceedings as XML) are left out."""
    try:
        issue = json.loads(data)
    except ValueError:
        raise ValueError("not JSON") from None
    if not isinstance(issue, dict) or not isinstance(issue.get("bulletinItemList"), list):
        raise ValueError("not a Vestník issue (no bulletinItemList)")
    forms = []
    for item in issue["bulletinItemList"]:
        if not isinstance(item, dict) or not isinstance(item.get("itemData"), str):
            continue
        try:
            form = json.loads(item["itemData"])
        except ValueError:
            continue  # an XML item: not a notice
        if isinstance(form, dict):
            forms.append({**form, "_id": item.get("submissionId") or form.get("id")})
    return str(issue.get("bulletinPublishDate") or "")[:10], forms


def flatten(node, out=None):
    """{business term: [values]} of a form, in document order."""
    out = {} if out is None else out
    if isinstance(node, dict):
        key, value = node.get("key"), node.get("value")
        if isinstance(key, str) and value not in (None, "", []):
            values = value if isinstance(value, list) else [value]
            out.setdefault(key, []).extend(str(v) for v in values if isinstance(v, (str, int, float)))
        for name, child in node.items():
            if name != "lang" and isinstance(child, (dict, list)):
                flatten(child, out)
    elif isinstance(node, list):
        for child in node:
            flatten(child, out)
    return out


def panels(node, name):
    """Every component called `name` under `node`, in document order."""
    found = []
    if isinstance(node, dict):
        if node.get("key") == name:
            found.append(node)
        for key, child in node.items():
            if key != "lang" and isinstance(child, (dict, list)):
                found += panels(child, name)
    elif isinstance(node, list):
        for child in node:
            found += panels(child, name)
    return found


def first(terms, key):
    return (terms.get(key) or [""])[0].strip()


def amount(text):
    """'1 016 259.29' -> '1016259.29'; '' when it isn't a number."""
    cleaned = re.sub(r"\s+", "", str(text)).replace(",", ".")
    try:
        float(cleaned)
    except ValueError:
        return ""
    return cleaned


def numbered(form, name, prefix):
    """{"ORG-0001": flattened panel, ...}: eForms ids by panel order (ÚVO
    names only some panels with their id)."""
    return {f"{prefix}-{index:04d}": flatten(panel) for index, panel in enumerate(panels(form, name), 1)}


def organisation_names(form):
    names = {}
    for ident, terms in numbered(form, "GR-Organisations_panel", "ORG").items():
        names[first(terms, "DL-Context-Org") or ident] = first(terms, "BT-500-Organization-Company")
    return names


def winners(form, names):
    """[(winner, value, currency)] of a result: each winning tender's lead
    tenderer and value."""
    parties = {
        ident: terms.get("OPT-300-Tenderer") or []
        for ident, terms in numbered(form, "GR-TenderingParty_panel", "TPA").items()
    }
    tenders = numbered(form, "GR-LotTender_panel", "TEN")
    won, decided = set(), False
    for terms in numbered(form, "GR-LotResult_panel", "RES").values():
        status = first(terms, "BT-142-LotResult")
        decided = decided or bool(status)
        if status == "selec-w":
            won.update(terms.get("OPT-320-LotResult") or [])
    if decided and not won:
        return []  # no lot was awarded (closed, no winner): its tenderers won nothing
    result = []
    for ident, terms in tenders.items():
        if decided and ident not in won:
            continue
        lead = next(iter(parties.get(first(terms, "OPT-310-Tender")) or []), "")
        name = names.get(lead, "")
        if name:
            value = amount(first(terms, "BT-720-Tender_value"))
            result.append((name, value, first(terms, "BT-720-Tender_currency") if value else ""))
    return list(dict.fromkeys(result))


def parse_form(form, issued):
    """A notice dict like leads_at_eforms.parse gives, or None for a form
    that is neither a call for tenders nor a result (a change, a summary ...)."""
    terms = flatten(form)
    kind = KINDS.get(first(terms, "BT-03-notice"))
    title = first(terms, "BT-21-Procedure")
    if not kind or not title:
        return None
    names = organisation_names(form)
    notice_id = first(terms, "BT-701-notice")
    changed = first(terms, "BT-758-notice").split(" ")[0]
    deadlines = sorted(day[:10] for day in terms.get("BT-131(d)-Lot", []) if re.match(r"\d{4}-\d\d-\d\d", day))
    value = amount(first(terms, "BT-27-Procedure_value"))
    return {
        "kind": kind,
        "id": str(form.get("_id") or notice_id),
        # an eForms procedure id; a national form has none: the first notice it corrects, or its own id
        "folder": first(terms, "BT-04-notice") or re.sub(r"-\d+$", "", changed) or notice_id,
        "notice_id": notice_id,
        "subtype": first(terms, "OPP-070-notice"),
        "issued": issued,
        "title": " ".join(title.split()),
        "description": " ".join(first(terms, "BT-24-Procedure").split()),
        "cpv": list(dict.fromkeys(c.strip() for k in CPV_TERMS for c in terms.get(k, []) if c.strip())),
        "places": list(dict.fromkeys(terms.get("BT-5071-Procedure", []) + terms.get("BT-5071-Lot", []))),
        "deadline": deadlines[0] if deadlines else "",
        "procedure": first(terms, "BT-105-Procedure"),
        "buyer": names.get(first(terms, "OPT-300-Procedure-Buyer"), "") or first(terms, "DL-Metadata-Partner"),
        "link": NOTICE_URL.format(id=form.get("_id")) if form.get("_id") else "",
        "value": value,
        "currency": first(terms, "BT-27-Procedure_currency") if value else "",
        "winners": winners(form, names) if kind == "award" else [],
    }


CPV_TERMS = ("BT-262-Procedure", "BT-263-Procedure", "BT-262-Lot", "BT-263-Lot")


def national_only(notice):
    """A below-threshold form (PF-...): eForms subtypes are numbers and go to TED as well."""
    return not notice["subtype"].isdigit()


def relevant(notice, prefixes):
    return any(code.startswith(prefixes) for code in notice["cpv"])


def cpv_prefixes(codes):
    """'72000000 48000000' -> ('72', '48'): a code's trailing zeros stand for its sub-codes."""
    return tuple(code.rstrip("0") or code for code in codes.split())


# --- reading, with the cache ------------------------------------------------------------


def cache_path():
    return config_directory() / CACHE_NAME


def read_cache():
    try:
        data = json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_cache(cache, today):
    oldest = (today - timedelta(days=CACHE_DAYS)).isoformat()
    kept = {name: entry for name, entry in cache.items() if str(entry.get("seen", "")) >= oldest}
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(kept, ensure_ascii=False, separators=(",", ":")) + "\n")


def usable(entry, prefixes):
    return (
        isinstance(entry, dict)
        and entry.get("v") == CACHE_VERSION
        and entry.get("cpv") == list(prefixes)
        and isinstance(entry.get("notices"), list)
    )


def download(url, get):
    """The bytes of an issue file: redirects are checked (public addresses
    only) and the size and time are capped. Raises requests.RequestException
    or ValueError."""
    response = public_get(url, get, headers=HEADERS, timeout=TIMEOUT, stream=True)
    try:
        response.raise_for_status()
        chunks, size, deadline = [], 0, time.monotonic() + ISSUE_SECONDS
        for chunk in response.iter_content(1024 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError(f"bigger than {MAX_BYTES // (1024 * 1024)} MB")
            if time.monotonic() > deadline:
                raise ValueError(f"not downloaded in {ISSUE_SECONDS} seconds")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        close = getattr(response, "close", None)
        if close:
            close()


def read_one(url, prefixes, get):
    """The relevant notices of one issue. Raises requests.RequestException
    or ValueError."""
    issued, forms = read_issue(download(url, get))
    notices = []
    for form in forms:
        try:
            notice = parse_form(form, issued)
        except (TypeError, AttributeError, KeyError):
            continue  # one odd form never costs the issue
        if notice and relevant(notice, prefixes):
            notices.append(notice)
    return notices


def collect(lookback, cpv, today=None, get=checked_get, log=print):
    """The national-only calls for tenders (still open) and all results of the issues
    the catalogue published in the last `lookback` days. Never raises for an
    issue: a broken one is logged and skipped; raises (requests.RequestException,
    ValueError) only when the catalogue itself can't be asked."""
    today = today or date.today()
    prefixes = cpv_prefixes(cpv)
    found = find_issues(today - timedelta(days=lookback), get=get)
    cache = read_cache()
    national = National(sources=len(found))
    ids = set()
    for name, url in found:
        entry = cache.get(name)
        if usable(entry, prefixes):
            notices = entry["notices"]
            entry["seen"] = today.isoformat()
        else:
            try:
                notices = read_one(url, prefixes, get)
            except (requests.RequestException, ValueError) as error:
                national.failed_sources += 1
                log(f"Vestník {name} skipped - it could not be read ({url}): {error}")
                continue
            cache[name] = {"v": CACHE_VERSION, "cpv": list(prefixes), "seen": today.isoformat(), "notices": notices}
        for notice in notices:
            if notice["id"] in ids:
                continue
            ids.add(notice["id"])
            if notice["kind"] == "award":
                national.awards.append(notice)
            elif not national_only(notice):
                national.on_ted += 1
            elif notice["deadline"] and notice["deadline"] < today.isoformat():
                national.expired += 1
            else:
                national.tenders.append(notice)
    try:
        write_cache(cache, today)
    except OSError as error:  # a full disk or a locked file never costs the run
        log(f"The Vestník cache could not be saved ({error}) - the notices will be read again next run.")
    return national
