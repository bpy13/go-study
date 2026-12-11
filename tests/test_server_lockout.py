"""The token check in front of everything, the lock-out and the log of failed attempts."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from gostudy import server
from tests.test_server import make_root


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    root = make_root(tmp_path)
    app = server.create_app(root, warm=False)
    clock = Clock()
    app.state.limiter = server.Limiter(clock=clock)
    token = json.loads((root / "local.json").read_text())["token"]
    return app, clock, token


def peer(app, host="127.0.0.1"):
    return TestClient(app, base_url="http://127.0.0.1", client=(host, 5000))


def test_only_the_token_prompt_is_served_without_the_token(setup):
    app, _, token = setup
    with peer(app) as c:
        prompt = c.get("/")
        assert prompt.status_code == 200 and 'id="login-form"' in prompt.text
        assert "app.js" not in prompt.text
        for path in ("/login.js", "/login.css", "/login.html"):
            assert c.get(path).status_code == 200, path
        refused = (
            "/app.js",
            "/app.css",
            "/sound.js",
            "/tokens.css",
            "/icon.svg",
            "/icon-192.png",
            "/apple-touch-icon.png",
            "/manifest.webmanifest",
            "/api/games",
            "/api/status",
            "/nothing-here",
        )
        for path in refused:
            r = c.get(path)
            assert r.status_code == 401, path
            assert r.json() == {"detail": "wrong or missing access token"}
        assert c.get("/app.js", headers={"X-Token": token}).status_code == 200


def test_a_wrong_cookie_or_header_is_refused_and_a_right_login_sets_the_cookie(setup):
    app, _, token = setup
    with peer(app) as c:
        assert c.post("/api/login", headers={"X-Token": "wrong" * 6}).status_code == 401
        assert c.post("/api/login").status_code == 401
        ok = c.post("/api/login", headers={"X-Token": token})
        assert ok.status_code == 200
        cookie = ok.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
        assert c.get("/app.js").status_code == 200
        c.cookies.set(server.COOKIE, "wrong" * 6)
        assert c.get("/app.js").status_code == 401


def test_the_login_cookie_is_secure_behind_https(setup):
    app, _, token = setup
    with peer(app) as c:
        r = c.post("/api/login", headers={"X-Token": token, "X-Forwarded-Proto": "https"})
        assert "secure" in r.headers["set-cookie"].lower()


def test_ten_wrong_tokens_block_the_address_for_an_hour(setup):
    app, clock, token = setup
    with peer(app) as c:
        for _ in range(9):
            assert c.get("/api/games", headers={"X-Token": "wrong" * 6}).status_code == 401
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 200
        assert c.get("/api/games", headers={"X-Token": "wrong" * 6}).status_code == 401  # 10th
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 429
        assert c.get("/").status_code == 429
        assert c.post("/api/login", headers={"X-Token": token}).status_code == 429
        clock.now += 3599
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 429
        clock.now += 2
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 200
    with peer(app, "203.0.113.20") as other:  # another address was never blocked
        assert other.get("/api/games", headers={"X-Token": token}).status_code == 200


def test_wrong_tokens_spread_over_more_than_ten_minutes_do_not_block(setup):
    app, clock, token = setup
    with peer(app) as c:
        for _ in range(30):
            clock.now += 100
            assert c.get("/api/games", headers={"X-Token": "wrong" * 6}).status_code == 401
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 200


def test_requests_with_no_token_never_lock_anyone_out(setup):
    app, _, token = setup
    with peer(app) as c:
        for _ in range(30):
            assert c.get("/app.js").status_code == 401
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 200


def test_behind_the_funnel_proxy_the_real_address_is_the_last_forwarded_one(setup):
    app, _, token = setup
    wrong = {"X-Token": "wrong" * 6}
    with peer(app) as c:  # a loopback peer: the funnel proxy
        for _ in range(10):
            # the caller may forge the first entry; the proxy appends the real one
            c.get("/api/games", headers=wrong | {"X-Forwarded-For": "1.2.3.4, 198.51.100.7"})
        r = c.get("/api/games", headers={"X-Token": token, "X-Forwarded-For": "198.51.100.7"})
        assert r.status_code == 429
        r = c.get("/api/games", headers={"X-Token": token, "X-Forwarded-For": "198.51.100.8"})
        assert r.status_code == 200
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 200  # the PC itself


def test_forwarded_for_is_ignored_from_a_non_loopback_peer(setup):
    app, _, token = setup
    with peer(app, "203.0.113.50") as c:
        for _ in range(10):
            c.get("/api/games", headers={"X-Token": "wrong" * 6, "X-Forwarded-For": "8.8.8.8"})
        assert c.get("/api/games", headers={"X-Token": token}).status_code == 429
    with peer(app, "203.0.113.51") as c:
        r = c.get("/api/games", headers={"X-Token": token, "X-Forwarded-For": "8.8.8.8"})
        assert r.status_code == 200


def test_failed_attempts_are_logged_without_the_token_tried(setup, caplog):
    app, _, token = setup
    tried = "SECRETGUESS" + "x" * 20
    with caplog.at_level(logging.INFO, logger="gostudy.server"), peer(app) as c:
        c.get(
            "/api/games?id=a-record.sgf",
            headers={"X-Token": tried, "X-Forwarded-For": "203.0.113.9"},
        )
        c.get("/app.js")
        c.post("/api/login", headers={"X-Token": tried})
    text = caplog.text
    assert "failed attempt" in text and "203.0.113.9" in text and "/api/games" in text
    assert "/app.js" in text and "/api/login" in text
    assert tried not in text and "SECRETGUESS" not in text and token not in text
    assert "a-record.sgf" not in text  # the path only, never the query
