# public_get() and checked_get() (cases/webs/leads_at_national.py) with real
# connections to a local server: the address is checked again once connected,
# because a host can resolve to another one the second time it is looked up.

import ast
import inspect
import io
import socket
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from cases.webs import leads_at, leads_at_gonogo, leads_at_national, leads_esa, leads_sk_vestnik
from cases.webs.leads_at_national import NotPublic, checked_get, is_public_url, public_get
from cases.wins import email_extract

REPO = Path(__file__).resolve().parent.parent
ANSWER = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nhi"


class Server:
    """A local server that keeps what it receives and always answers "hi"."""

    def __init__(self):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.received = []
        self.connected = threading.Event()
        self.done = threading.Event()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        try:
            connection, _address = self.listener.accept()
            self.connected.set()
            with connection:
                connection.settimeout(5)
                data = connection.recv(65536)
                self.received.append(data)
                if data:
                    connection.sendall(ANSWER)
        except OSError:
            pass
        finally:
            self.done.set()


@pytest.fixture
def server(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    running = Server()
    yield running
    running.listener.close()


@pytest.fixture
def connects_locally(monkeypatch):
    """portal.example is public when is_public_url() looks it up (conftest),
    and this PC when the connection is made."""
    real = socket.getaddrinfo

    def getaddrinfo(host, *arguments, **options):
        return real("127.0.0.1" if host == "portal.example" else host, *arguments, **options)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def nothing_was_sent(server):
    assert server.connected.wait(5), "no connection was made, so the test checks nothing"
    assert server.done.wait(10)
    return b"".join(server.received) == b""


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_an_address_that_turns_local_when_connecting_gets_nothing(server, connects_locally, scheme):
    url = f"{scheme}://portal.example:{server.port}/a.pdf"
    assert is_public_url(url)

    with pytest.raises(requests.ConnectionError, match="not a public web address: 127.0.0.1"):
        public_get(url, timeout=5)

    assert nothing_was_sent(server)


def test_a_redirect_to_such_an_address_gets_nothing(server, connects_locally):
    target = f"http://portal.example:{server.port}/a.pdf"

    def get(url, **kwargs):
        if url != target:
            response = requests.Response()
            response.status_code = 302
            response.headers["Location"] = target
            response.raw = io.BytesIO()
            return response
        return checked_get(url, **kwargs)

    with pytest.raises(requests.ConnectionError, match="not a public web address"):
        public_get("https://start.example/a.pdf", get, timeout=5)

    assert nothing_was_sent(server)


def test_a_link_in_an_email_to_such_an_address_gets_nothing(server, connects_locally, tmp_path):
    with pytest.raises(requests.ConnectionError, match="not a public web address"):
        email_extract.download_pdf_link(f"http://portal.example:{server.port}/a.pdf", tmp_path, "x")

    assert nothing_was_sent(server)


def test_an_allowed_address_is_read_as_usual(server, connects_locally, monkeypatch):
    monkeypatch.setattr(leads_at_national, "is_global", lambda _address: True)

    response = public_get(f"http://portal.example:{server.port}/a.pdf", timeout=5, stream=True)

    assert (response.status_code, response.content) == (200, b"hi")


def test_a_proxy_still_works(server, monkeypatch):
    monkeypatch.delenv("NO_PROXY")
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{server.port}")

    assert public_get("http://portal.example/a.pdf", timeout=5).content == b"hi"
    assert server.received[0].startswith(b"GET http://portal.example/a.pdf ")


# --- the real runs use it -----------------------------------------------------------------


@pytest.fixture
def adapters(monkeypatch):
    """The kind of adapter each request went through; none is sent."""
    used = []

    def send(self, request, **kwargs):
        used.append((type(self).__name__, request.url))
        raise requests.ConnectionError("not sent in a test")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return used


def test_the_leads_downloads_check_the_connection(adapters, monkeypatch):
    monkeypatch.setattr(leads_at_national, "discover_sources", lambda get, log: [("A", "https://portal.example/list")])
    monkeypatch.setattr(
        leads_sk_vestnik, "find_issues", lambda since, get: [("1/2026", "https://data.slovensko.sk/download?id=1")]
    )

    leads_at_national.collect(3, "72000000", log=lambda message: None)
    leads_sk_vestnik.collect(3, "72000000", log=lambda message: None)
    leads_at_gonogo.documents(SimpleNamespace(number="1-2026", source="x", documents_url="https://portal.example/docs"))

    assert adapters == [
        ("PublicAdapter", "https://portal.example/list"),
        ("PublicAdapter", "https://data.slovensko.sk/download?id=1"),
        ("PublicAdapter", "https://portal.example/docs"),
    ]


@pytest.mark.parametrize("run", [leads_at.run, leads_esa.run, leads_at_gonogo.assess])
def test_a_run_passes_the_checked_get_on(run):
    assert inspect.signature(run).parameters["get"].default is checked_get


def test_no_module_that_downloads_from_links_uses_plain_requests_get():
    modules = [email_extract, leads_at, leads_at_gonogo, leads_at_national, leads_esa, leads_sk_vestnik]
    # A module that starts to use public_get() belongs in the list above.
    users = {path for path in (REPO / "cases").rglob("*.py") if "public_get(" in path.read_text(encoding="utf-8")}
    assert users <= {Path(module.__file__).resolve() for module in modules}
    for module in modules:
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
            plain = isinstance(node, ast.Attribute) and node.attr == "get" and ast.unparse(node.value) == "requests"
            assert not plain, f"{module.__name__}:{node.lineno}"


def test_a_refusal_is_a_requests_error():
    assert issubclass(NotPublic, requests.RequestException)
