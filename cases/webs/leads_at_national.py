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
#
# Every address a notice or the catalogue gives is fetched only when its
# host resolves to public addresses, and each redirect is checked the same
# way before it is followed (public_get) - never this PC or the local network.
# The address of the open connection is checked too, before anything is sent
# (checked_get).

import ipaddress
import json
import socket
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse

import requests
import urllib3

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
CACHE_VERSION = 2  # entries of another version are read again
REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)
HEADERS = {"User-Agent": "boring-stuff-leadsAT (open data reader)"}


@dataclass
class National:
    tenders: list = field(default_factory=list)  # eForms notice dicts, kind "tender"
    awards: list = field(default_factory=list)  # eForms notice dicts, kind "award"
    sources: int = 0
    failed_sources: int = 0


class NotPublic(requests.RequestException):
    """The address (or a redirect) leads to this PC or the local network."""


def resolve(host, port):
    """The addresses `host` resolves to (a hook for the tests)."""
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def is_global(address):
    try:
        return ipaddress.ip_address(str(address).split("%", 1)[0]).is_global
    except ValueError:
        return False


def is_public_url(url):
    """http(s) to a host whose every address is public - never this PC or
    the local network, whatever a notice or catalogue entry says."""
    try:
        parsed = urlparse(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass  # a name, not an address
    try:
        addresses = resolve(host, port)
    except (OSError, UnicodeError, ValueError):
        return False
    return bool(addresses) and all(is_global(address) for address in addresses)


def checked(sock):
    """The open connection `sock`, if it leads to a public address."""
    address = sock.getpeername()[0]
    if not is_global(address):
        sock.close()
        raise NotPublic(f"not a public web address: {address}")
    return sock


# _new_conn is internal to urllib3: if an update renames it, the check stops
# working without an error. The tests with a local server notice that.
class PublicHTTPConnection(urllib3.connection.HTTPConnection):
    def _new_conn(self):
        return checked(super()._new_conn())


class PublicHTTPSConnection(urllib3.connection.HTTPSConnection):
    def _new_conn(self):
        return checked(super()._new_conn())


class PublicHTTPPool(urllib3.HTTPConnectionPool):
    ConnectionCls = PublicHTTPConnection


class PublicHTTPSPool(urllib3.HTTPSConnectionPool):
    ConnectionCls = PublicHTTPSConnection


class PublicAdapter(requests.adapters.HTTPAdapter):
    """Checks the address of every connection before anything is sent. With a
    proxy it can't: the proxy looks up the host and connects to it, and may
    itself be in the local network. Proxy connections are left as they are."""

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": PublicHTTPPool, "https": PublicHTTPSPool}


def checked_get(url, **kwargs):
    """requests.get that connects only to public addresses. is_public_url()
    looks a host up, and requests looks it up again to connect: the second
    answer can be another one. A refusal is a requests.ConnectionError. The
    session is new each time, as downloads run in several threads."""
    with requests.Session() as session:
        for scheme in ("http://", "https://"):
            session.mount(scheme, PublicAdapter())
        return session.get(url, **kwargs)


def public_get(url, get=None, **kwargs):
    """get(url) that refuses a non-public address and follows at most
    REDIRECTS redirects itself, checking each one first. Raises NotPublic
    (a requests.RequestException). Leave `get` out, or pass checked_get on:
    plain requests.get doesn't check the address it connects to."""
    get = get or checked_get
    for _hop in range(REDIRECTS + 1):
        if not is_public_url(url):
            raise NotPublic(f"not a public web address: {url}")
        response = get(url, allow_redirects=False, **kwargs)
        location = (response.headers or {}).get("Location") if response.status_code in REDIRECT_CODES else None
        if not location:
            return response
        close = getattr(response, "close", None)
        if close:
            close()
        url = urljoin(url, location)
    raise NotPublic(f"more than {REDIRECTS} redirects")


def discover_sources(get=checked_get, log=print):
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


def collect(lookback, cpv, today=None, get=checked_get, log=print):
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
            response = public_get(url, get, headers=HEADERS, timeout=TIMEOUT)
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
        todo = [
            (item_url, changed) for item_url, changed in recent if needs_reading(cache.get(item_url), changed, prefixes)
        ]
        failed = 0
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for (item_url, changed), result in zip(
                todo, pool.map(lambda item: fetch_notice(item[0], get), todo), strict=True
            ):
                if isinstance(result, Exception):
                    failed += 1
                    continue
                cache[item_url] = cache_entry(result, changed, today, prefixes)
        if failed:
            log(f"National source {name}: {failed} of {len(todo)} notices could not be read.")
        for item_url, _changed in recent:
            notice = (cache.get(item_url) or {}).get("notice")
            if not notice or not relevant(notice, prefixes) or notice["id"] in seen_notices:
                continue
            seen_notices.add(notice["id"])
            notice = {**notice, "source_url": item_url}
            (national.tenders if notice["kind"] == "tender" else national.awards).append(notice)
    try:
        write_cache(cache, today)
    except OSError as error:  # a full disk or a locked file never costs the run
        log(f"The national cache could not be saved ({error}) - the notices will be read again next run.")
    return national


def cache_entry(notice, changed, today, prefixes):
    """What the cache keeps of a notice: always its kind and CPV codes, so a
    later change of leadsAT.cpv can tell which to read again; the whole
    notice only when it is relevant now (the cache stays small)."""
    return {
        "v": CACHE_VERSION,
        "changed": changed,
        "seen": today.isoformat(),
        "kind": notice["kind"] if notice else None,
        "cpv": notice["cpv"] if notice else [],
        "notice": notice if notice and relevant(notice, prefixes) else None,
    }


def needs_reading(entry, changed, prefixes):
    """True when the cached entry is missing, changed, of an older version,
    or relevant to today's CPV codes without the notice kept."""
    if not isinstance(entry, dict) or entry.get("v") != CACHE_VERSION or entry.get("changed") != changed:
        return True
    if entry.get("notice"):
        return False
    light = {"kind": entry.get("kind"), "cpv": entry.get("cpv") or []}
    return bool(light["kind"]) and relevant(light, prefixes)


def fetch_notice(url, get):
    """The parsed notice, None for a notice leadsAT doesn't read (another
    format or kind), or the exception when it couldn't be fetched."""
    try:
        response = public_get(url, get, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as error:
        return error
    try:
        return leads_at_eforms.parse(response.content)
    except leads_at_eforms.NotEforms:
        return None
