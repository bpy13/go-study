"""The review server answers only requests addressed to this PC (Host allow-list, Task 10)."""

import json
import re
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_server import make_root

from gostudy import server

ALLOWED = [
    "127.0.0.1:8030",
    "localhost:8030",
    "LOCALHOST",
    "[::1]:8030",
    "192.168.0.2:8030",
    "10.1.2.3:8030",
    "172.16.0.9",
    "100.101.102.103:8030",  # a Tailscale address
    "[fd7a:115c:a1e0::1]:8030",  # a Tailscale IPv6 address
    "pc.example.ts.net",  # what `tailscale serve` passes on
    "pc.example.ts.net:8453",
    "pc.example.ts.net.",
]
REFUSED = [
    "",
    "evil.example.com",
    "evil.example.com:8030",
    "ts.net",
    ".ts.net",
    "pc.example.ts.net.evil.com",
    "8.8.8.8",
    "8.8.8.8:8030",
    "0.0.0.0:8030",
    "[2001:4860:4860::8888]:8030",
    "100.128.0.1",  # just outside Tailscale's range
    "[::1",
]


@pytest.mark.parametrize("host", ALLOWED)
def test_hosts_of_this_pc_are_allowed(host):
    assert server.host_allowed(host)


@pytest.mark.parametrize("host", REFUSED)
def test_other_hosts_are_refused(host):
    assert not server.host_allowed(host)


def test_the_pc_own_name_is_allowed():
    assert server.host_allowed(socket.gethostname().upper() + ":8030")


def test_names_from_local_json_are_allowed(tmp_path):
    root = make_root(tmp_path)
    (root / "local.json").write_text(json.dumps({"allowed_hosts": ["Study-PC.lan:8030", 7]}))
    app = server.create_app(root, warm=False)
    with TestClient(app, base_url="http://study-pc.lan:8030") as c:
        assert c.get("/").status_code == 200
    with TestClient(app, base_url="http://other.lan:8030") as c:
        assert c.get("/").status_code == 421


@pytest.fixture
def app(tmp_path):
    return server.create_app(make_root(tmp_path), warm=False)


def test_a_foreign_host_gets_neither_page_nor_api(app):
    token = app.state.settings["token"]
    with TestClient(app, base_url="http://evil.example.com") as c:
        page = c.get("/")
        api = c.get("/api/games", headers={"Authorization": f"Bearer {token}"})
    assert page.status_code == 421 and "<html" not in page.text.lower()
    assert api.status_code == 421 and "games" not in api.json()
    assert page.headers["X-Content-Type-Options"] == "nosniff"


def test_tailscale_https_name_serves_page_and_still_needs_token(app):
    token = app.state.settings["token"]
    with TestClient(app, base_url="https://pc.example.ts.net:8453") as c:
        assert c.get("/").status_code == 200
        assert c.get("/api/games").status_code == 401
        ok = c.get("/api/games", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200 and "games" in ok.json()


def test_remote_port_8453():
    """tools/remote.ps1 defaults to 8453 (not 8443), and README and service.json say the same."""
    root = Path(__file__).resolve().parent.parent
    script = (root / "tools" / "remote.ps1").read_text(encoding="utf-8")
    assert "[int]$Port = 8453" in script
    assert "$port = $Port" in script
    assert "8443" not in re.sub(r"-Port 8443.*", "", script)
    assert json.loads((root / "service.json").read_text())["services"][0]["tailnetPort"] == 8453
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert ":8453/" in readme and ":8443/" not in readme
