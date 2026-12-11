"""The review server against a fake engine (tests/fakes/fake_katago.py) and records made here."""

import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gostudy import records, server

FAKE_ENGINE = Path(__file__).with_name("fakes") / "fake_katago.py"

GAME19 = (
    b"(;GM[1]FF[4]SZ[19]KM[6.5]RU[Chinese]PB[Black Player]PW[White Player]DT[2026-01-02]"
    b"RE[B+R];B[pd];W[dp];B[pp];W[dd];B[];W[qf])"
)
GAME13_HANDICAP = b"(;GM[1]FF[4]SZ[13]HA[2]KM[0.5]AB[dj][jd]PB[A]PW[B];W[dd];B[jj];W[gg])"
GAME9 = b"(;GM[1]FF[4]SZ[9]DT[2025-05-05];B[ee];W[cc];B[gc])"
BIG = b"(;GM[1]FF[4]SZ[25];B[aa])"
BROKEN = b"this is not sgf"


def make_root(tmp_path: Path, behavior: dict | None = None) -> Path:
    root = tmp_path / "repo"
    build = root / "engine" / "fake-build"
    build.mkdir(parents=True)
    shutil.copy(FAKE_ENGINE, build / "katago.py")
    (build / "behavior.json").write_text(json.dumps(behavior or {}))
    (build / "analysis_example.cfg").write_text("")
    (root / "engine" / "networks").mkdir()
    (root / "engine" / "networks" / "net.bin.gz").write_bytes(b"")
    write_pointer(root, "fake-build", "net-one")
    games = root / "games"
    (games / "club").mkdir(parents=True)
    (games / "game19.sgf").write_bytes(GAME19)
    (games / "club" / "handicap13.SGF").write_bytes(GAME13_HANDICAP)
    (games / "nine.sgf").write_bytes(GAME9)
    (games / "big.sgf").write_bytes(BIG)
    (games / "broken.sgf").write_bytes(BROKEN)
    (games / "notes.txt").write_text("not a record")
    (root / "outside.sgf").write_bytes(GAME9)  # beside games/, never to be served
    return root


def write_pointer(root: Path, build: str, network: str) -> None:
    ptr = {
        "build": build,
        "network": network,
        "katago": f"engine/{build}/katago.exe",
        "model": "engine/networks/net.bin.gz",
        "analysis_config": f"engine/{build}/analysis_example.cfg",
        "overrides": "",
    }
    (root / "engine" / "current").write_text(json.dumps(ptr))


@pytest.fixture
def root(tmp_path):
    return make_root(tmp_path)


def client_for(root: Path):
    app = server.create_app(root, warm=False)
    token = json.loads((root / "local.json").read_text())["token"]
    c = TestClient(app, base_url="http://127.0.0.1")
    c.headers["Authorization"] = f"Bearer {token}"
    return app, c


@pytest.fixture
def api(root):
    app, c = client_for(root)
    with c:
        yield app, c


def wait_review(c, gid, visits=None, limit=180.0):
    params = {"id": gid} | ({"visits": visits} if visits else {})
    end = time.monotonic() + limit
    while True:
        r = c.get("/api/review", params=params)
        body = r.json()
        if body.get("status") != "running" or time.monotonic() > end:
            return r
        time.sleep(0.05)


# -- token ---------------------------------------------------------------------------------
def test_token_made_on_first_start_and_kept(root):
    server.create_app(root, warm=False)
    first = json.loads((root / "local.json").read_text())
    assert len(first["token"]) >= 30 and first["visits"] == server.DEFAULT_VISITS
    server.create_app(root, warm=False)
    assert json.loads((root / "local.json").read_text())["token"] == first["token"]


def test_every_api_request_needs_the_token(api):
    _, c = api
    assert c.get("/api/games").status_code == 200
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}):
        assert c.get("/api/games", headers=headers).status_code == 401
        assert c.get("/api/review", params={"id": "nine.sgf"}, headers=headers).status_code == 401
    token = c.headers.pop("Authorization")[7:]
    assert c.get("/api/game", params={"id": "nine.sgf"}).status_code == 401
    assert c.get("/api/games", headers={"X-Token": token}).status_code == 200


# -- records -------------------------------------------------------------------------------
def test_list_reads_records_and_skips_broken_ones_with_a_reason(api):
    _, c = api
    body = c.get("/api/games").json()
    by_id = {g["id"]: g for g in body["games"]}
    assert set(by_id) == {"game19.sgf", "club/handicap13.SGF", "nine.sgf"}
    g = by_id["game19.sgf"]
    assert (g["size"], g["komi"], g["rules"], g["moves"]) == (19, 6.5, "chinese", 6)
    assert (g["black"], g["result"], g["date"]) == ("Black Player", "B+R", "2026-01-02")
    assert g["bytes"] == len(GAME19)
    assert by_id["nine.sgf"]["komi"] == 6.5  # no KM: the Japanese default
    skipped = {s["id"]: s["reason"] for s in body["skipped"]}
    assert "board size 25" in skipped["big.sgf"]
    assert "not a readable SGF" in skipped["broken.sgf"]


def test_handicap_game_has_its_stones_and_white_first(api):
    _, c = api
    g = c.get("/api/game", params={"id": "club/handicap13.SGF"}).json()
    assert g["handicap"] == 2 and g["setup"] == {"B": ["D4", "K10"], "W": []}
    assert g["first_player"] == "W"
    assert g["move_list"] == [["W", "D10"], ["B", "K4"], ["W", "G7"]]


def test_pass_is_a_move(api):
    _, c = api
    g = c.get("/api/game", params={"id": "game19.sgf"}).json()
    assert g["move_list"][4] == ["B", "pass"]


@pytest.mark.parametrize(
    "gid", ["../outside.sgf", "club/../../outside.sgf", "/etc/passwd", "C:/x.sgf", "notes.txt", ""]
)
def test_nothing_outside_games_is_read(api, gid):
    _, c = api
    assert c.get("/api/game", params={"id": gid}).status_code in (404, 422)
    assert c.get("/api/review", params={"id": gid}).status_code in (404, 422)


def test_initials_only_for_logs():
    assert records.initials("Some Long Name") == "S.L.N."
    assert records.initials("") == "?"


# -- review --------------------------------------------------------------------------------
def test_whole_game_review_then_cached(api, root):
    app, c = api
    r = wait_review(c, "game19.sgf", visits=7)
    body = r.json()
    assert r.status_code == 200 and body["status"] == "done", body
    turns = body["turns"]
    assert [t["turn"] for t in turns] == list(range(7))
    assert turns[0]["move"] is None
    # the fake's lead falls 0.5 a turn: each Black move loses 0.5, each White move gains
    assert turns[1]["move"] == ["B", "Q16"] and turns[1]["pointsLost"] == 0.5
    assert turns[2]["pointsLost"] == 0.0
    assert turns[3]["best"][0]["move"] == "C3" and turns[3]["best"][0]["pv"] == ["C3", "D4", "E5"]
    assert turns[3]["visits"] == 7
    assert body["mistakes"][0] == {"turn": 1, "move": ["B", "Q16"], "pointsLost": 0.5}
    files = list((root / "cache" / "review").glob("*.json"))
    assert len(files) == 1 and "-v7.json" in files[0].name
    started = app.state.engine.starts
    files[0].write_text(json.dumps({**json.loads(files[0].read_text()), "marker": 1}))
    again = c.get("/api/review", params={"id": "game19.sgf", "visits": 7}).json()
    assert again["status"] == "done" and again["marker"] == 1
    assert app.state.engine.starts == started


def test_handicap_review_sends_stones_and_first_player(api):
    _, c = api
    body = wait_review(c, "club/handicap13.SGF").json()
    assert body["status"] == "done" and body["total"] == 4


def test_review_survives_an_engine_crash(tmp_path):
    root = make_root(tmp_path, {"crash_after": 3})
    app, c = client_for(root)
    with c:
        body = wait_review(c, "game19.sgf").json()
        assert body["status"] == "done", body
        assert len(body["turns"]) == 7
        assert app.state.engine.starts == 2


def test_engine_restarts_after_an_update_and_cache_follows_the_version(api, root):
    app, c = api
    assert wait_review(c, "nine.sgf").json()["engine"] == "fake-build+net-one"
    write_pointer(root, "fake-build", "net-two")
    body = wait_review(c, "nine.sgf").json()
    assert body["status"] == "done" and body["engine"] == "fake-build+net-two"
    assert app.state.engine.starts == 2
    assert len(list((root / "cache" / "review").glob("*.json"))) == 2


def test_review_asked_during_an_update_is_cached_under_the_engine_that_answered(tmp_path):
    root = make_root(tmp_path, {"delay": 0.4})  # wide window: old engine still mid-review
    cache = root / "cache" / "review"
    app, c = client_for(root)
    with c:
        end = time.monotonic() + 120
        while c.get("/api/review", params={"id": "nine.sgf"}).json().get("done", 0) < 1:
            assert time.monotonic() < end
            time.sleep(0.02)
        write_pointer(root, "fake-build", "net-two")  # the old engine still has a query open
        c.get("/api/review", params={"id": "game19.sgf"})  # so the old engine answers this
        while len(list(cache.glob("*.json"))) < 2:
            assert time.monotonic() < end
            time.sleep(0.02)
        names = sorted(p.name for p in cache.glob("*.json"))
        assert all("net-one" in n for n in names), names
        assert app.state.engine.starts == 1


def test_failed_review_stays_failed_until_asked_again(tmp_path, monkeypatch):
    from gostudy import review

    monkeypatch.setattr(review, "ANSWER_TIMEOUT", 3)
    monkeypatch.setattr(review, "RETRIES", 0)
    root = make_root(tmp_path, {"silent": True})
    log = root / "engine" / "fake-build" / "queries.log"
    _, c = client_for(root)
    with c:
        r = wait_review(c, "nine.sgf")
        assert r.status_code == 503 and "no answer" in r.json()["error"]
        end = time.monotonic() + 120  # the fake reads the terminate line when it gets to it
        while not (log.exists() and "terminate" in log.read_text()):
            assert time.monotonic() < end
            time.sleep(0.05)
        sent = log.read_text().splitlines()
        assert json.loads(sent[-1])["action"] == "terminate"
        for _ in range(3):  # the page polls: no new query each time
            assert c.get("/api/review", params={"id": "nine.sgf"}).status_code == 503
        assert log.read_text().splitlines() == sent
        r = c.get("/api/review", params={"id": "nine.sgf", "retry": 1})
        assert r.json()["status"] == "running"


def test_missing_engine_is_reported_not_crashed(api, root):
    _, c = api
    (root / "engine" / "current").unlink()
    r = c.get("/api/review", params={"id": "nine.sgf"})
    assert r.status_code == 503 and "no engine" in r.json()["error"]


# -- try a move ----------------------------------------------------------------------------
def test_try_a_move_gives_its_verdict(api):
    _, c = api
    r = c.post("/api/analyze", json={"id": "nine.sgf", "turn": 2,
                                      "moves": [{"color": "B", "point": "E3"}]})  # fmt: skip
    body = r.json()
    assert r.status_code == 200, body
    assert body["turn"] == 3 and body["move"] == ["B", "E3"] and body["pointsLost"] == 0.5
    assert body["moves"] == [["B", "E5"], ["W", "C7"], ["B", "E3"]]
    assert body["before"]["turn"] == 2


def test_position_alone_and_bad_tries(api):
    _, c = api
    plain = c.post("/api/analyze", json={"id": "nine.sgf", "turn": 1}).json()
    assert plain["turn"] == 1 and "pointsLost" not in plain
    occupied = c.post("/api/analyze", json={"id": "nine.sgf", "turn": 1,
                                            "moves": [{"color": "W", "point": "E5"}]})  # fmt: skip
    assert occupied.status_code == 400 and "Illegal" in occupied.json()["detail"]
    off = c.post("/api/analyze", json={"id": "nine.sgf", "turn": 0,
                                       "moves": [{"color": "B", "point": "Q16"}]})  # fmt: skip
    assert off.status_code == 422
    late = c.post("/api/analyze", json={"id": "nine.sgf", "turn": 9})
    assert late.status_code == 422


# -- a board played on the phone (no record) -----------------------------------------------
def test_position_from_the_phone_board(api, root):
    _, c = api
    empty = c.post("/api/position", json={"size": 9, "komi": 7})
    assert empty.status_code == 200, empty.text
    assert empty.json()["turn"] == 0 and empty.json()["toPlay"] == "B"
    assert empty.json()["best"]
    body = {
        "size": 13, "komi": 0.5, "rules": "chinese", "black": ["D10", "K4"], "first": "W",
        "moves": [{"color": "W", "point": "D4"}, {"color": "B", "point": "pass"}],
        "visits": 50,
    }  # fmt: skip
    r = c.post("/api/position", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["turn"] == 2 and r.json()["toPlay"] == "W"
    q = json.loads((root / "engine" / "fake-build" / "queries.log").read_text().splitlines()[-1])
    assert q["boardXSize"] == 13 and q["komi"] == 0.5 and q["rules"] == "chinese"
    assert q["initialStones"] == [["B", "D10"], ["B", "K4"]] and q["maxVisits"] == 50
    assert q["moves"] == [["W", "D4"], ["B", "pass"]] and q["analyzeTurns"] == [2]


def test_position_refuses_bad_boards(api):
    _, c = api
    for body in (
        {"size": 9, "komi": 7, "moves": [{"color": "B", "point": "Q16"}]},  # off the board
        {"size": 9, "komi": 7, "black": ["Z1"]},
        {"size": 25, "komi": 7},
        {"size": 19, "komi": 7, "rules": "made-up"},
    ):
        assert c.post("/api/position", json=body).status_code == 422, body
    taken = {"size": 9, "komi": 7, "moves": [{"color": "B", "point": "E5"},
                                             {"color": "W", "point": "E5"}]}  # fmt: skip
    r = c.post("/api/position", json=taken)
    assert r.status_code == 400 and "Illegal" in r.json()["detail"]
    assert c.post("/api/position", json={"size": 9, "komi": 7},
                  headers={"Authorization": "Bearer wrong"}).status_code == 401  # fmt: skip


def test_newer_position_cancels_the_one_still_with_the_engine(tmp_path):
    import threading

    root = make_root(tmp_path, {"delay": 1.5})
    _, c = client_for(root)
    with c:
        first = {}
        t = threading.Thread(
            target=lambda: first.update(r=c.post("/api/position", json={"size": 9, "komi": 7}))
        )
        t.start()
        log = root / "engine" / "fake-build" / "queries.log"
        deadline = time.monotonic() + 120
        while not (log.exists() and log.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        newer = {"size": 9, "komi": 7, "moves": [{"color": "B", "point": "E5"}]}
        second = c.post("/api/position", json=newer)
        t.join(20)
        assert first["r"].status_code == 409 and "newer" in first["r"].json()["detail"]
        assert second.status_code == 200 and second.json()["turn"] == 1
        # the stop for the old query may reach the engine just after the newer query
        while '"terminate"' not in log.read_text() and time.monotonic() < deadline:
            time.sleep(0.05)
        sent = [json.loads(line) for line in log.read_text().splitlines()]
        assert any(m.get("action") == "terminate" for m in sent)


def test_parse_reads_a_phone_file_without_saving_it(api, root):
    _, c = api
    before = sorted(p.name for p in (root / "games").rglob("*"))
    r = c.post("/api/parse", content=GAME13_HANDICAP)
    assert r.status_code == 200, r.text
    g = r.json()
    want = records.parse(GAME13_HANDICAP).detail()
    assert g["size"] == 13 and g["first_player"] == "W" and len(g["setup"]["B"]) == 2
    assert g["setup"] == want["setup"] and g["move_list"] == want["move_list"]
    assert c.post("/api/parse", content=BROKEN).status_code == 422
    assert sorted(p.name for p in (root / "games").rglob("*")) == before


# -- the phone page ------------------------------------------------------------------------
def test_phone_page_is_served_only_with_the_token_and_with_safe_headers(root):
    _, c = client_for(root)
    token = c.headers.pop("Authorization")[7:]
    with c:
        assert c.get("/api/games").status_code == 401  # the data needs the token
        for path in ("/app.js", "/app.css", "/tokens.css", "/icon.svg", "/manifest.webmanifest"):
            assert c.get(path).status_code == 401, path  # so do the page's own files
        assert c.post("/api/login", headers={"X-Token": token}).status_code == 200  # sets cookie
        page = c.get("/")
        assert page.status_code == 200 and "<title>Go review</title>" in page.text
        assert "default-src 'self'" in page.headers["content-security-policy"]
        assert page.headers["x-content-type-options"] == "nosniff"
        for path in (
            "/app.js",
            "/app.css",
            "/tokens.css",
            "/icon.svg",
            "/icon-192.png",
            "/icon-512.png",
            "/apple-touch-icon.png",
        ):
            assert c.get(path).status_code == 200, path
        assert c.get("/app.js").headers["content-type"].startswith("text/javascript")
        manifest = c.get("/manifest.webmanifest")
        assert manifest.headers["content-type"].startswith("application/manifest+json")
        assert manifest.json()["display"] == "standalone"
        assert c.get("/api/games").status_code == 200  # the cookie opens the data too


def test_phone_page_menu_is_short_and_save_asks_for_a_name(root):
    """The owner, 2026-12-09: no "open a game", no "save to the PC's games folder", no "use a
    different access token" in the menu; Save .sgf asks for the name and saves on the PC."""
    _, c = client_for(root)
    with c:
        c.headers["X-Token"] = c.headers.pop("Authorization")[7:]
        page = c.get("/").text
        script = c.get("/app.js").text
    for gone in (
        "Open a game",
        "open-file",
        "pc-games",
        "save-pc",
        "forget-token",
        "different access",
    ):
        assert gone not in page and gone not in script, gone
    assert 'id="save-name"' in page and 'id="save-dialog"' in page
    assert "/api/games?name=" in script and "isSecureContext" in script


def test_upload_keeps_a_typed_name_as_it_is(api, root):
    _, c = api
    other = NEW_GAME.replace(b"dp", b"cc")
    r = c.post("/api/games", params={"name": "對局 3月4日 v2.sgf"}, content=other).json()
    assert r == {"id": "對局 3月4日 v2.sgf", "already": False}
    assert (root / "games" / r["id"]).read_bytes() == other


def test_phone_page_serves_nothing_outside_its_folder(api):
    _, c = api
    for path in (
        "/local.json",
        "/../local.json",
        "/%2e%2e/local.json",
        "/games/nine.sgf",
        "/../../pyproject.toml",
        "/server.py",
    ):
        r = c.get(path)
        assert r.status_code == 404 or "token" not in r.text, path


def test_empty_games_folder_lists_nothing(tmp_path):
    root = make_root(tmp_path)
    shutil.rmtree(root / "games")
    _, c = client_for(root)
    with c:
        assert c.get("/api/games").json() == {"games": [], "skipped": []}
        assert c.get("/").status_code == 200


# -- adding a record from the phone ----------------------------------------------------------
NEW_GAME = b"(;GM[1]FF[4]SZ[19]KM[6.5]DT[2026-03-04];B[dd];W[pp];B[dp])"


def test_upload_good_file_is_saved_and_listed(api, root):
    _, c = api
    r = c.post("/api/games", params={"name": "My game (1).sgf"}, content=NEW_GAME)
    assert r.status_code == 200 and r.json()["already"] is False
    gid = r.json()["id"]
    assert (root / "games" / gid).read_bytes() == NEW_GAME
    assert gid in [g["id"] for g in c.get("/api/games").json()["games"]]


def test_upload_same_content_is_not_saved_twice_and_same_name_is_not_overwritten(api, root):
    _, c = api
    first = c.post("/api/games", params={"name": "x.sgf"}, content=NEW_GAME).json()
    again = c.post("/api/games", params={"name": "y.sgf"}, content=NEW_GAME).json()
    assert again == {"id": first["id"], "already": True}
    other = NEW_GAME.replace(b"dp", b"pd")
    second = c.post("/api/games", params={"name": "x.sgf"}, content=other).json()
    assert second["id"] != first["id"]
    assert (root / "games" / first["id"]).read_bytes() == NEW_GAME


def test_upload_bad_file_is_refused_and_nothing_is_saved(api, root):
    _, c = api
    before = sorted(p.name for p in (root / "games").iterdir())
    for body in (BROKEN, b"", b"(;GM[1]SZ[19])"):
        assert c.post("/api/games", params={"name": "a.sgf"}, content=body).status_code == 422
    assert sorted(p.name for p in (root / "games").iterdir()) == before


def test_upload_too_large_is_refused(api, root):
    _, c = api
    big = b"(;GM[1]SZ[19]C[" + b"x" * records.MAX_BYTES + b"];B[dd])"
    assert c.post("/api/games", params={"name": "big.sgf"}, content=big).status_code == 413


def test_upload_needs_the_token(api, root):
    _, c = api
    before = sorted(p.name for p in (root / "games").iterdir())
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}):
        r = c.post("/api/games", params={"name": "a.sgf"}, content=NEW_GAME, headers=headers)
        assert r.status_code == 401
    assert sorted(p.name for p in (root / "games").iterdir()) == before


@pytest.mark.parametrize(
    "name", ["../../evil.sgf", "..\\..\\evil", "C:\\x\\a.sgf", "", "a\x00b.sgf", "/etc/p.sgf"]
)
def test_upload_name_cannot_leave_the_games_folder(api, root, name):
    _, c = api
    r = c.post("/api/games", params={"name": name}, content=NEW_GAME)
    assert r.status_code == 200
    saved = (root / "games" / r.json()["id"]).resolve()
    assert saved.parent == (root / "games").resolve() and saved.suffix == ".sgf"
    assert not (root / "evil.sgf").exists()


# -- every engine move, not five -------------------------------------------------------------
def _eight_moves(n: int) -> dict:
    return {
        "turnNumber": 3,
        "rootInfo": {"winrate": 0.5, "scoreLead": 1.0, "visits": 400},
        "moveInfos": [
            {"move": f"A{k + 1}", "order": k, "winrate": 0.5, "scoreLead": 1.0 - k,
             "visits": 100 - k, "pv": [f"A{k + 1}", "B2", "C3"]}
            for k in reversed(range(n))
        ],
    }  # fmt: skip


def test_a_position_with_more_than_five_moves_keeps_them_all():
    from gostudy import review

    best = review.summarize(_eight_moves(12))["best"]
    assert [b["move"] for b in best] == [f"A{k + 1}" for k in range(12)]
    assert best[0]["pv"] == ["A1", "B2", "C3"] and best[11]["pv"] == ["A12"]  # small answer
    assert all({"winrate", "scoreLead", "visits"} <= set(b) for b in best)


def test_the_phone_page_draws_every_move_it_is_given(root):
    _, c = client_for(root)
    with c:
        script = c.get("/app.js").text
        css = c.get("/app.css").text
    assert "a.best.slice" not in script and "a.best.forEach" in script
    assert "LOW_VISITS" in script and ".few" in css


def test_an_old_review_with_five_moves_still_opens(api, root):
    _, c = api
    r = wait_review(c, "game19.sgf", visits=7, limit=240)
    path = next((root / "cache" / "review").glob("*.json"))
    old = json.loads(path.read_text())
    for t in old["turns"]:
        t["best"] = t["best"][:5]
    path.write_text(json.dumps(old))
    again = c.get("/api/review", params={"id": "game19.sgf", "visits": 7}).json()
    assert r.status_code == 200 and again["status"] == "done" and len(again["turns"]) == 7
