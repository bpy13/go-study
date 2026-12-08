"""Whole-game review and single-position analysis on the long-lived engine.

A review is one analysis query over every position of a game (KataGo's analyzeTurns). It runs
in the background; asking again returns its progress and the turns done so far, and once it is
finished it is kept on disk under cache/review/ by the record's hash, the engine version and the
visits, so the same game is never analysed twice on the same engine.

Win chance and score lead are always from Black's side. A move's points lost is how much its
player's score lead dropped from the position before it to the position after it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

from gostudy import records
from gostudy.engine import Engine, EngineError, read_pointer, version_key

log = logging.getLogger("gostudy.review")

BEST_MOVES = 5  # moves that keep a full variation; the others keep their first stone only
PV_LENGTH = 12
MISTAKES = 10
ANSWER_TIMEOUT = 900  # seconds to wait for one position; a gpu queue job slows the engine
TRY_PRIORITY = 10  # a tried move goes ahead of a running review
RETRIES = 2


def base_query(game: records.Game, moves: list[tuple[str, str]], visits: int) -> dict:
    stones = [[c, p] for c in ("B", "W") for p in game.setup[c]]
    q = {
        "moves": [list(m) for m in moves],
        "rules": game.rules,
        "komi": game.komi,
        "boardXSize": game.size,
        "boardYSize": game.size,
        "maxVisits": visits,
    }
    if stones:
        q["initialStones"] = stones
    if not moves or game.first_player != moves[0][0]:
        q["initialPlayer"] = game.first_player
    return q


def summarize(msg: dict) -> dict:
    root = msg.get("rootInfo", {})
    infos = sorted(msg.get("moveInfos", []), key=lambda i: i.get("order", 0))
    return {
        "turn": int(msg.get("turnNumber", 0)),
        "winrate": round(float(root.get("winrate", 0.5)), 4),
        "scoreLead": round(float(root.get("scoreLead", 0.0)), 2),
        "visits": int(root.get("visits", 0)),
        "best": [
            {
                "move": i.get("move", ""),
                "winrate": round(float(i.get("winrate", 0.5)), 4),
                "scoreLead": round(float(i.get("scoreLead", 0.0)), 2),
                "visits": int(i.get("visits", 0)),
                "pv": list(i.get("pv", []))[: PV_LENGTH if n < BEST_MOVES else 1],
            }
            for n, i in enumerate(infos)
        ],
    }


def add_losses(turns: list[dict], moves: list[tuple[str, str]]) -> list[dict]:
    """Fill in each turn's played move and what it lost. turns[t] is the position after t
    moves; turns[t] gets the move that led to it."""
    for t in range(1, len(turns)):
        colour, mv = moves[t - 1]
        sign = 1 if colour == "B" else -1
        before, after = turns[t - 1], turns[t]
        turns[t]["move"] = [colour, mv]
        turns[t]["pointsLost"] = round(
            max(0.0, sign * (before["scoreLead"] - after["scoreLead"])), 1
        )
        turns[t]["winrateLost"] = round(max(0.0, sign * (before["winrate"] - after["winrate"])), 4)
    if turns:
        turns[0]["move"] = None
        turns[0]["pointsLost"] = None
        turns[0]["winrateLost"] = None
    return turns


def mistakes(turns: list[dict]) -> list[dict]:
    played = [t for t in turns if t.get("pointsLost")]
    played.sort(key=lambda t: (-t["pointsLost"], t["turn"]))
    return [
        {"turn": t["turn"], "move": t["move"], "pointsLost": t["pointsLost"]}
        for t in played[:MISTAKES]
    ]


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text)[:80]


class Job:
    def __init__(self, key: str, total: int):
        self.key = key
        self.total = total
        self.turns: dict[int, dict] = {}
        self.error = ""
        self.done = False
        self.result: dict = {}
        self.started = time.monotonic()
        self.seconds = 0.0


class Reviews:
    def __init__(self, root: Path, engine: Engine, library: records.Library):
        self.root = root
        self.engine = engine
        self.library = library
        self.cache_dir = root / "cache" / "review"
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._position_cancel: threading.Event | None = None

    def cache_path(self, game: records.Game, visits: int) -> Path:
        version = version_key(read_pointer(self.root))
        return self.cache_dir / f"{game.sha256[:32]}-{_slug(version)}-v{visits}.json"

    def review(self, game_id: str, visits: int, retry: bool = False) -> dict:
        """The finished review, or the progress of a running one (started if need be). A
        failed review stays failed (status "error") until the caller asks with retry=True, so
        polling never restarts it again and again."""
        game = self.library.get(game_id)
        try:
            path = self.cache_path(game, visits)
        except EngineError as e:
            return {"status": "error", "error": str(e)}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            data["status"] = "done"
            return data
        with self._lock:
            job = self._jobs.get(str(path))
            if job is None or (job.error and retry):
                job = Job(str(path), len(game.moves) + 1)
                self._jobs[job.key] = job
                threading.Thread(
                    target=self._run, args=(job, game, visits, path), daemon=True
                ).start()
        if job.error:
            return {"status": "error", "error": job.error}
        if job.done:
            return {**job.result, "status": "done"}
        done = sorted(job.turns.values(), key=lambda t: t["turn"])
        return {
            "status": "running",
            "id": game.id,
            "done": len(done),
            "total": job.total,
            "visits": visits,
            "seconds": round(time.monotonic() - job.started, 1),
            "turns": done,
        }

    def _run(self, job: Job, game: records.Game, visits: int, path: Path) -> None:
        log.info(
            "review %s (B %s, W %s, %d moves, %d visits)",
            game.sha256[:8], records.initials(game.black), records.initials(game.white),
            len(game.moves), visits,
        )  # fmt: skip
        query = base_query(game, game.moves, visits)
        versions = set()  # engines that answered: the engine restarts only between queries
        try:
            for attempt in range(RETRIES + 1):
                missing = [t for t in range(job.total) if t not in job.turns]
                if not missing:
                    break
                try:
                    q = {**query, "analyzeTurns": missing}
                    for msg in self.engine.answers(q, len(missing), ANSWER_TIMEOUT):
                        versions.add(self.engine.version)
                        s = summarize(msg)
                        job.turns[s["turn"]] = s
                except EngineError as e:
                    if "refused" in str(e) or attempt == RETRIES:
                        raise
                    log.warning("review %s: %s; asking again", game.sha256[:8], e)
            turns = add_losses([job.turns[t] for t in range(job.total)], game.moves)
            job.seconds = round(time.monotonic() - job.started, 1)
            result = {
                "id": game.id,
                "engine": self.engine.version,
                "visits": visits,
                "seconds": job.seconds,
                "total": job.total,
                "turns": turns,
                "mistakes": mistakes(turns),
            }
            # Saved under the engine that really answered: the weekly update may have switched
            # engine/current after this review was asked for. Mixed engines: not saved at all.
            if len(versions) == 1:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                final = (
                    self.cache_dir / f"{game.sha256[:32]}-{_slug(versions.pop())}-v{visits}.json"
                )
                tmp = final.with_name(final.name + ".tmp")
                tmp.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
                tmp.replace(final)
            else:
                log.info("review %s answered by more than one engine: not cached", game.sha256[:8])
            job.result = result
            job.done = True
            log.info("review %s done in %.1f s", game.sha256[:8], job.seconds)
        except (EngineError, OSError) as e:
            job.error = str(e)
            log.warning("review %s failed: %s", game.sha256[:8], e)
        finally:
            if job.done:
                with self._lock:
                    self._jobs.pop(job.key, None)

    def position(self, game: records.Game, visits: int) -> dict:
        """The position after all of `game.moves` (a board the phone page is playing on, not a
        record in games/): its win chance, score lead and best moves. One board, one owner: a
        newer position cancels the one still with the engine (Cancelled), so stepping through
        moves never piles work up on the card."""
        n = len(game.moves)
        query = base_query(game, game.moves, visits)
        query.update(analyzeTurns=[n], priority=TRY_PRIORITY)
        cancel = threading.Event()
        with self._lock:
            if self._position_cancel is not None:
                self._position_cancel.set()
            self._position_cancel = cancel
        try:
            msg = next(iter(self.engine.answers(query, 1, 300, cancel=cancel)))
        finally:
            with self._lock:
                if self._position_cancel is cancel:
                    self._position_cancel = None
        pos = summarize(msg)
        pos["toPlay"] = (
            ("W" if game.moves[-1][0] == "B" else "B") if game.moves else game.first_player
        )
        return pos

    def analyze(self, game_id: str, turn: int, extra: list[tuple[str, str]], visits: int) -> dict:
        """The position after `turn` moves of the game and then the tried moves. With tried
        moves, the last one gets its points lost against the position before it."""
        game = self.library.get(game_id)
        if not 0 <= turn <= len(game.moves):
            raise ValueError(f"turn must be 0 to {len(game.moves)}")
        moves = game.moves[:turn] + extra
        query = base_query(game, moves, visits)
        n = len(moves)
        turns = [n - 1, n] if extra else [n]
        query.update(analyzeTurns=turns, priority=TRY_PRIORITY)
        got = {s["turn"]: s for s in map(summarize, self.engine.answers(query, len(turns), 300))}
        pos = got[n]
        pos["moves"] = [list(m) for m in moves]
        if extra:
            before = got[n - 1]
            colour = extra[-1][0]
            sign = 1 if colour == "B" else -1
            pos["move"] = list(extra[-1])
            pos["pointsLost"] = round(max(0.0, sign * (before["scoreLead"] - pos["scoreLead"])), 1)
            pos["winrateLost"] = round(max(0.0, sign * (before["winrate"] - pos["winrate"])), 4)
            pos["before"] = before
        return pos
