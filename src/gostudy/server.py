"""The review server for the phone page (FastAPI, port 8030 on all interfaces).

    python -m gostudy.server            serve (tools\\serve.ps1 starts it detached)

Every request but the token prompt (login.html, login.js, login.css, POST /api/login) needs the
access token from local.json (generated on first start): "Authorization: Bearer <token>",
"X-Token: <token>" or the cookie the prompt sets. Nothing else is served before that, the page's
own files included. Ten wrong tokens from one address in ten minutes block it for an hour
(Limiter); failed attempts are logged (time, address, path, never the token tried).
Behind `tailscale funnel` the client address is the last X-Forwarded-For entry, read only when
the request came from this PC's own funnel proxy (a loopback peer). Game records are read from
games/ only.
Only requests addressed to this PC are answered (host_allowed): its own name, a loopback,
home-network or Tailscale address, a Tailscale name (as `tailscale serve` passes it on) or a name
listed in local.json "allowed_hosts". Others get 421, so a web page elsewhere cannot reach the
server through DNS rebinding.
Logs (logs/server.log) name players by initials only and never hold a record's file name.
"""

from __future__ import annotations

import argparse
import collections
import hmac
import ipaddress
import json
import logging
import logging.handlers
import mimetypes
import re
import secrets
import socket
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from gostudy import records
from gostudy.engine import Cancelled, Engine, EngineError
from gostudy.review import Reviews

ROOT = Path(__file__).resolve().parents[2]
WEB = Path(__file__).resolve().parent / "web"  # the phone page (plain HTML/CSS/JS)
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")  # Windows' registry may say text/plain
PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",  # revalidate, so a new page version shows at once
}
PORT = 8030
HOST = "0.0.0.0"
# Visits per position. Measured in Task 4 (docs/study-results/review-speed.md): a 250-move
# game takes about a minute alone at this setting. Both can be set in local.json.
DEFAULT_VISITS = 160
DEFAULT_TRY_VISITS = 400
MAX_VISITS = 10000

log = logging.getLogger("gostudy.server")


def load_settings(root: Path) -> dict:
    """local.json (git-ignored): the token, made on first start, and the visits settings."""
    path = root / "local.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    changed = False
    if not isinstance(data.get("token"), str) or len(data["token"]) < 20:
        data["token"] = secrets.token_urlsafe(24)
        changed = True
    for key, default in (("visits", DEFAULT_VISITS), ("try_visits", DEFAULT_TRY_VISITS)):
        if not isinstance(data.get(key), int) or not 1 <= data[key] <= MAX_VISITS:
            data[key] = default
            changed = True
    if changed:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
    return data


# Tailscale gives each device a 100.64.0.0/10 address (not "private" to Python) and an IPv6 one
# in fd7a:115c:a1e0::/48; its names end in .ts.net (MagicDNS and `tailscale serve`'s https name).
TAILSCALE_NETS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),
)
TAILSCALE_SUFFIX = ".ts.net"


def _host_name(header: str) -> str:
    """The Host header without its port, lower case, no trailing dot ("" when malformed)."""
    header = header.strip().lower()
    if header.startswith("["):  # [IPv6]:port
        end = header.find("]")
        return header[1:end] if end > 0 else ""
    name = header.rsplit(":", 1)[0] if header.count(":") == 1 else header
    return name.rstrip(".")


def host_allowed(header: str, extra: frozenset[str] = frozenset()) -> bool:
    """Whether a request's Host header names this PC on a network the phone page is meant for."""
    name = _host_name(header)
    if not name:
        return False
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return (
            name in extra
            or name in ("localhost", socket.gethostname().lower())
            or (name.endswith(TAILSCALE_SUFFIX) and len(name) > len(TAILSCALE_SUFFIX))
        )
    if ip.is_loopback or ip.is_link_local or any(ip in net for net in TAILSCALE_NETS):
        return True
    return ip.is_private and not ip.is_unspecified and not ip.is_multicast


def _extra_hosts(settings: dict) -> frozenset[str]:
    names = settings.get("allowed_hosts") or []
    if not isinstance(names, list):
        return frozenset()
    return frozenset(_host_name(n) for n in names if isinstance(n, str) and _host_name(n))


COOKIE = "gostudy_token"
# The token prompt: the only files served before the token check.
LOGIN_FILES = {"/login.html", "/login.js", "/login.css"}
LOGIN_API = "/api/login"


class Limiter:
    """Lock-out: `limit` wrong tokens from one address within `window` s block it for `block` s."""

    def __init__(self, limit=10, window=600.0, block=3600.0, clock=time.monotonic, cap=10000):
        self.limit, self.window, self.block, self.clock, self.cap = limit, window, block, clock, cap
        self.fails: dict[str, collections.deque] = {}
        self.until: dict[str, float] = {}

    def blocked(self, addr: str) -> bool:
        end = self.until.get(addr)
        if end is None:
            return False
        if self.clock() >= end:
            del self.until[addr]
            return False
        return True

    def wrong(self, addr: str) -> bool:
        """Record a wrong token; True when this one blocks the address."""
        now = self.clock()
        if len(self.fails) >= self.cap:  # a flood of addresses: forget the oldest
            self.fails.pop(next(iter(self.fails)), None)
        q = self.fails.setdefault(addr, collections.deque())
        q.append(now)
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            self.until[addr] = now + self.block
            del self.fails[addr]
            return True
        return False


def client_address(request: Request) -> str:
    """The caller's address. A loopback peer is this PC's funnel proxy (or this PC itself): it
    passes the real one as the last X-Forwarded-For entry (earlier ones the caller can forge)."""
    peer = request.client.host if request.client else ""
    try:
        local = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        local = False
    forwarded = request.headers.get("x-forwarded-for", "")
    if local and forwarded:
        last = forwarded.split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(last))
        except ValueError:
            pass
    return peer or "?"


def token_given(request: Request) -> str | None:
    """The token the request carries (header first, then the cookie), None when it has none."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-token") or request.cookies.get(COOKIE) or None


class Move(BaseModel):
    color: str = Field(pattern="^[BW]$")
    point: str = Field(pattern="^([A-HJ-T](1[0-9]|[1-9])|pass)$")


class TryRequest(BaseModel):
    id: str
    turn: int = Field(ge=0)
    moves: list[Move] = Field(default_factory=list, max_length=60)
    visits: int | None = Field(default=None, ge=1, le=MAX_VISITS)


POINT = "^[A-HJ-T](1[0-9]|[1-9])$"
MAX_POSITION_MOVES = 1000


class PositionRequest(BaseModel):
    """A board the phone page is playing on: its rules and every move from the start."""

    size: int = Field(ge=2, le=records.MAX_SIZE)
    komi: float = Field(ge=-150, le=150)
    rules: str = Field(
        default="japanese", pattern="^(" + "|".join(sorted(set(records.RULES.values()))) + ")$"
    )
    black: list[str] = Field(default_factory=list, max_length=361)
    white: list[str] = Field(default_factory=list, max_length=361)
    first: str = Field(default="B", pattern="^[BW]$")
    moves: list[Move] = Field(default_factory=list, max_length=MAX_POSITION_MOVES)
    visits: int | None = Field(default=None, ge=1, le=MAX_VISITS)


def _on_board(point: str, size: int) -> bool:
    return point == "pass" or (records.COLUMNS.index(point[0]) < size and int(point[1:]) <= size)


def create_app(root: Path = ROOT, engine: Engine | None = None, warm: bool = True) -> FastAPI:
    settings = load_settings(root)
    token = settings["token"].encode()
    engine = engine or Engine(root)
    library = records.Library(root / "games")
    reviews = Reviews(root, engine, library)

    @asynccontextmanager
    async def lifespan(app):
        if warm:  # start the engine now, so the first review does not wait for it
            threading.Thread(target=_warm, args=(engine,), daemon=True).start()
        yield
        engine.close()

    app = FastAPI(title="go-study review", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.engine, app.state.reviews, app.state.settings = engine, reviews, settings

    limiter = Limiter()
    app.state.limiter = limiter

    def token_state(request: Request) -> str:
        given = token_given(request)
        if given is None:
            return "missing"
        return "ok" if hmac.compare_digest(given.encode(), token) else "wrong"

    extra_hosts = _extra_hosts(settings)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        t0 = time.monotonic()
        limiter = app.state.limiter
        path = request.url.path
        if not host_allowed(request.headers.get("host", ""), extra_hosts):
            log.warning("%s refused: not addressed to this PC", request.method)
            response = JSONResponse({"detail": "unknown host name for this server"}, 421)
        elif limiter.blocked(addr := client_address(request)):
            log.warning("blocked address %s: %s %s", addr, request.method, path)
            response = JSONResponse({"detail": "too many wrong tokens: try again later"}, 429)
        else:
            state = token_state(request)
            if state == "ok" or path in LOGIN_FILES or path == LOGIN_API:
                response = await call_next(request)
            elif state == "missing" and path in ("/", "/index.html"):
                response = FileResponse(WEB / "login.html")  # the token prompt, nothing more
            else:
                locked = state == "wrong" and limiter.wrong(addr)
                log.warning(
                    "failed attempt (%s token): %s %s from %s%s", state, request.method, path,
                    addr, ", address now blocked" if locked else "",
                )  # fmt: skip
                response = JSONResponse({"detail": "wrong or missing access token"}, 401)
        for name, value in PAGE_HEADERS.items():
            response.headers.setdefault(name, value)
        route = request.scope.get("route")
        log.info(
            "%s %s %s %.0f ms", request.method, getattr(route, "path", "?"),
            response.status_code, (time.monotonic() - t0) * 1000,
        )  # fmt: skip
        return response

    @app.exception_handler(records.RecordError)
    async def record_error(request: Request, exc: records.RecordError):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(EngineError)
    async def engine_error(request: Request, exc: EngineError):
        status = 400 if "refused" in str(exc) else 503
        return JSONResponse({"detail": str(exc)}, status_code=status)

    @app.exception_handler(Cancelled)
    async def cancelled(request: Request, exc: Cancelled):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.post(LOGIN_API)
    def login(request: Request):
        """The token prompt's check: right token, set the cookie that opens the page's files."""
        given = token_given(request)
        addr = client_address(request)
        if given is None or not hmac.compare_digest(given.encode(), token):
            if given is not None:
                limiter.wrong(addr)
            log.warning("failed attempt (login): %s from %s", LOGIN_API, addr)
            return JSONResponse({"detail": "wrong or missing access token"}, 401)
        response = JSONResponse({"ok": True})
        secure = (
            request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
        )
        response.set_cookie(
            COOKIE, given, max_age=365 * 86400, httponly=True, samesite="strict", secure=secure
        )
        return response

    @app.get("/api/games")
    def list_games():
        games, broken = library.scan()
        return {"games": [g.summary() for g in games], "skipped": broken}

    @app.post("/api/games")
    async def add_game(request: Request, name: str = "game.sgf"):
        """Save an SGF sent as the raw request body into games/ (checked first, size-limited)."""
        too_big = HTTPException(
            413, f"file too large for a game record (limit {records.MAX_BYTES} bytes)"
        )
        if int(request.headers.get("content-length") or 0) > records.MAX_BYTES:
            raise too_big
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > records.MAX_BYTES:
                raise too_big
        if not data:
            raise HTTPException(422, "nothing was sent")
        try:
            gid, already = records.save_upload(library.games_dir, name, bytes(data))
        except records.RecordError as e:
            raise HTTPException(422, str(e)) from None
        log.info("record added (%d bytes, duplicate=%s)", len(data), already)
        return {"id": gid, "already": already}

    @app.get("/api/game")
    def one_game(id: str):
        return library.get(id).detail()

    @app.get("/api/review")
    def review(id: str, visits: int | None = None, retry: bool = False):
        v = visits or settings["visits"]
        if not 1 <= v <= MAX_VISITS:
            raise HTTPException(422, f"visits must be 1 to {MAX_VISITS}")
        out = reviews.review(id, v, retry=retry)
        if out.get("status") == "error":
            return JSONResponse(out, status_code=503)
        return out

    @app.post("/api/analyze")
    def analyze(req: TryRequest):
        game = library.get(req.id)
        for m in req.moves:
            if m.point != "pass" and (
                records.COLUMNS.index(m.point[0]) >= game.size or int(m.point[1:]) > game.size
            ):
                raise HTTPException(422, f"{m.point} is off a {game.size}x{game.size} board")
        try:
            return reviews.analyze(
                req.id, req.turn, [(m.color, m.point) for m in req.moves],
                req.visits or settings["try_visits"],
            )  # fmt: skip
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post("/api/position")
    def position(req: PositionRequest):
        """Analyse the board the phone page is playing on (no record needed)."""
        for p in req.black + req.white:
            if not re.match(POINT, p) or not _on_board(p, req.size):
                raise HTTPException(422, f"{p} is not a point on a {req.size}x{req.size} board")
        for m in req.moves:
            if not _on_board(m.point, req.size):
                raise HTTPException(422, f"{m.point} is off a {req.size}x{req.size} board")
        game = records.Game(
            id="", size=req.size, komi=req.komi, rules=req.rules, handicap=0,
            setup={"B": req.black, "W": req.white},
            moves=[(m.color, m.point) for m in req.moves], first_player=req.first,
        )  # fmt: skip
        return reviews.position(game, req.visits or settings["try_visits"])

    @app.post("/api/parse")
    async def parse_sgf(request: Request):
        """Read an SGF sent from the phone without saving it anywhere: the board to open."""
        if int(request.headers.get("content-length") or 0) > records.MAX_BYTES:
            raise HTTPException(413, "file too large for a game record")
        data = await request.body()
        if len(data) > records.MAX_BYTES:
            raise HTTPException(413, "file too large for a game record")
        try:
            return records.parse(data, "phone.sgf").detail()
        except records.RecordError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/status")
    def status():
        return {"engine": engine.version, "visits": settings["visits"]}

    # The phone page: static files, served only with the token (the middleware checks it).
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def _warm(engine: Engine) -> None:
    try:
        engine.start()
    except (EngineError, OSError) as e:
        log.warning("engine not started: %s", e)


def setup_logging(root: Path) -> None:
    (root / "logs").mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        root / "logs" / "server.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handlers: list[logging.Handler] = [handler]
    if sys.stderr is not None:  # none under pythonw (the detached start)
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers)


def main(argv: list[str] | None = None) -> int:
    import uvicorn

    ap = argparse.ArgumentParser(prog="gostudy.server")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    args = ap.parse_args(argv)
    setup_logging(ROOT)
    app = create_app(ROOT)
    log.info("serving on port %d", args.port)
    # access_log off: uvicorn's line would carry the query string (a record's file name).
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, log_config=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
