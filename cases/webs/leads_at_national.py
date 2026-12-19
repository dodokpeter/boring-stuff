# National Austrian notices for leadsAT (issue #165): the Kerndatenquellen
# (core data sources) that contracting authorities register on data.gv.at
# under BVergG 2018. Each source is an XML list of notices with the time
# each last changed; each notice is an eForms XML (leads_at_eforms.py).
#
# Every run finds the sources through data.gv.at's catalogue search, reads
# each list, and fetches only the notices that changed in the lookback
# window. A notice already read (same URL, same change time) comes from
# ~/.boring-stuff/leadsAT-national-cache.json instead of the network. A
# source that can't be read or isn't a notice list is logged and skipped -
# it never stops the run.

import ipaddress
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urlparse

import requests

from cases.webs import leads_at_eforms
from core.configuration.user_conf import config_directory, write_atomically

HUB_URL = "https://www.data.gv.at/api/hub/search/search"
HUB_QUERY = "kerndaten"
HUB_PAGE = 100
KDQ = "{http://www.brz.gv.at/eproc/kdq/20180626}"
TIMEOUT = 30
WORKERS = 8
MAX_NOTICES_PER_SOURCE = 4000  # the newest, when a source changed more in the window
CACHE_NAME = "leadsAT-national-cache.json"
CACHE_DAYS = 120
HEADERS = {"User-Agent": "boring-stuff-leadsAT (open data reader)"}


@dataclass
class National:
    tenders: list = field(default_factory=list)  # eForms notice dicts, kind "tender"
    awards: list = field(default_factory=list)  # eForms notice dicts, kind "award"
    sources: int = 0
    failed_sources: int = 0


def is_public_url(url):
    """http(s) to a named host or a public address - never this PC or the
    local network, whatever a notice or catalogue entry says."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True  # a name, not an address


def discover_sources(get=requests.get, log=print):
    """[(name, URL)] of every Kerndatenquelle registered on data.gv.at."""
    sources, page = {}, 0
    while True:
        response = get(
            HUB_URL, params={"q": HUB_QUERY, "limit": HUB_PAGE, "page": page}, headers=HEADERS, timeout=TIMEOUT
        )
        response.raise_for_status()
        result = response.json().get("result") or {}
        for dataset in result.get("results") or []:
            title = dataset.get("title")
            name = (title.get("de") or next(iter(title.values()), "")) if isinstance(title, dict) else str(title or "")
            for distribution in dataset.get("distributions") or []:
                for url in as_list(distribution.get("access_url")):
                    if isinstance(url, str) and is_public_url(url):
                        sources.setdefault(url, short_name(name))
        page += 1
        if page * HUB_PAGE >= int(result.get("count") or 0) or not result.get("results"):
            return [(name, url) for url, name in sources.items()]


def as_list(value):
    return value if isinstance(value, list) else [value]


def short_name(title):
    """'Metadatensatz zur Kerndaten-Sammlung gemäß BVergG 2018 von 'ANKÖ ...'' -> 'ANKÖ ...'."""
    for marker in (" von '", " von "):
        if marker in title:
            return title.split(marker, 1)[1].strip(" '")
    return title


def read_list(data):
    """[(item URL, last changed)] of a Kerndatenquelle. Raises ValueError
    if it isn't one."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError(f"not valid XML ({error})") from None
    if root.tag != f"{KDQ}kdq":
        raise ValueError(f"not a notice list (<{root.tag.split('}')[-1]}>)")
    items = []
    for item in root.iter(f"{KDQ}item"):
        url = item.find(f"{KDQ}url")
        if url is not None and url.text and url.text.strip():
            items.append((url.text.strip(), item.get("lastmod", "")))
    return items


def relevant(notice, prefixes):
    """A call for tenders or a result with one of the CPV codes (or their sub-codes)."""
    return notice["kind"] in ("tender", "award") and any(code.startswith(prefixes) for code in notice["cpv"])


def cpv_prefixes(codes):
    """'72000000 48000000' -> ('72', '48'): a code's trailing zeros stand for its sub-codes."""
    return tuple(code.rstrip("0") or code for code in codes.split())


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
    kept = {url: entry for url, entry in cache.items() if str(entry.get("seen", "")) >= oldest}
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(kept, ensure_ascii=False, separators=(",", ":")) + "\n")


def collect(lookback, cpv, today=None, get=requests.get, log=print):
    """The relevant national calls for tenders and results changed in the
    last `lookback` days. Never raises for a source: a broken one is
    logged and skipped; raises only when data.gv.at itself can't be searched."""
    today = today or date.today()
    since = (today - timedelta(days=lookback)).isoformat()
    prefixes = cpv_prefixes(cpv)
    sources = discover_sources(get=get, log=log)
    cache = read_cache()
    national = National(sources=len(sources))
    seen_notices = set()
    for name, url in sources:
        try:
            response = get(url, headers=HEADERS, timeout=TIMEOUT)
            response.raise_for_status()
            items = read_list(response.content)
        except (requests.RequestException, ValueError) as error:
            national.failed_sources += 1
            log(f"National source skipped - {name} ({url}): {error}")
            continue
        recent = sorted((item for item in items if item[1][:10] >= since), key=lambda item: item[1], reverse=True)
        if len(recent) > MAX_NOTICES_PER_SOURCE:
            log(f"National source {name}: {len(recent)} changed notices, the newest {MAX_NOTICES_PER_SOURCE} read.")
            recent = recent[:MAX_NOTICES_PER_SOURCE]
        recent = [item for item in recent if is_public_url(item[0])]
        todo = [
            (item_url, changed) for item_url, changed in recent if cache.get(item_url, {}).get("changed") != changed
        ]
        failed = 0
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for (item_url, changed), result in zip(
                todo, pool.map(lambda item: fetch_notice(item[0], get), todo), strict=True
            ):
                if isinstance(result, Exception):
                    failed += 1
                    continue
                cache[item_url] = {
                    "changed": changed,
                    "seen": today.isoformat(),
                    "notice": result if result and relevant(result, prefixes) else None,
                }
        if failed:
            log(f"National source {name}: {failed} of {len(todo)} notices could not be read.")
        for item_url, _changed in recent:
            notice = (cache.get(item_url) or {}).get("notice")
            if not notice or notice["id"] in seen_notices:
                continue
            seen_notices.add(notice["id"])
            notice = {**notice, "source_url": item_url}
            (national.tenders if notice["kind"] == "tender" else national.awards).append(notice)
    write_cache(cache, today)
    return national


def fetch_notice(url, get):
    """The parsed notice, None for a notice leadsAT doesn't read (another
    format or kind), or the exception when it couldn't be fetched."""
    try:
        response = get(url, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as error:
        return error
    try:
        return leads_at_eforms.parse(response.content)
    except leads_at_eforms.NotEforms:
        return None
