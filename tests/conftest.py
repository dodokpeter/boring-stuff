import pytest

from core import addons, stats


@pytest.fixture(autouse=True)
def isolated_usage_stats(tmp_path, monkeypatch):
    """Every test gets its own throwaway ~/.boring-stuff/usage.jsonl -
    running the test suite must never write into the real one, since
    (almost) every command's main() now calls record_usage()."""
    monkeypatch.setattr(stats.Path, "home", lambda: tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def no_installed_addons(monkeypatch):
    """The tests check Boring Stuff itself, whatever addons this computer
    has. tests/test_addons.py puts the real lookup back."""
    monkeypatch.setattr(addons, "installed_entries", list)
    monkeypatch.setattr(addons, "_loaded", None)


# Host names the leadsAT tests use, and what they resolve to; any other
# name doesn't resolve. No test asks a real DNS server.
FAKE_DNS = {
    "intranet.example": ["192.168.1.1"],
    "rebind.example": ["93.184.216.34", "127.0.0.1"],
    "data.slovensko.sk": ["93.184.216.34"],
}


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    from cases.webs import leads_at_national

    def resolve(host, port):
        if host in FAKE_DNS:
            return FAKE_DNS[host]
        if host.endswith(".example") or host.endswith(".europa.eu"):
            return ["93.184.216.34"]
        raise OSError(f"{host} does not resolve in the tests")

    monkeypatch.setattr(leads_at_national, "resolve", resolve)
