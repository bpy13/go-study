"""One long-lived KataGo analysis engine (JSON over stdin/stdout) for the review server.

The engine comes from engine/current. It is started on first use, restarted by itself when it
dies, and restarted when engine/current points somewhere new (after an update) as soon as no
query is in flight. A query's answers arrive on a queue; a dead engine ends every open query
with an EngineError, so the caller can ask again.
"""

from __future__ import annotations

import itertools
import json
import logging
import queue
import subprocess
import threading
from pathlib import Path

from gostudy import katago

log = logging.getLogger("gostudy.engine")

# Win chance and score always from Black's side, whatever the build's config says. More,
# smaller analysis threads keep the card busy across the many positions of a whole game.
SERVER_OVERRIDES = (
    "reportAnalysisWinratesAs=BLACK,numAnalysisThreads=16,numSearchThreadsPerAnalysisThread=2,"
    "logToStderr=false,logAllRequests=false,logSearchInfo=false"
)
STOP = object()  # put on a query's queue when the engine dies
CANCEL_POLL = 0.2  # seconds between looks at a query's cancel flag


class Cancelled(Exception):
    """The caller gave the query up (a newer position was asked for)."""


class EngineError(Exception):
    """The engine is missing, died, or refused a query."""


def read_pointer(root: Path) -> dict:
    cur = root / "engine" / "current"
    if not cur.exists():
        raise EngineError("no engine yet: run tools/update.ps1 first")
    return json.loads(cur.read_text(encoding="utf-8"))


def version_key(ptr: dict) -> str:
    """What makes an analysis different: the build and the network."""
    return f"{ptr.get('build', '?')}+{ptr.get('network', '?')}"


def command(root: Path, ptr: dict) -> list[str]:
    cmd = katago.engine_command((root / ptr["katago"]).parent)
    overrides = ",".join(x for x in (ptr.get("overrides", ""), SERVER_OVERRIDES) if x)
    return cmd + [
        "analysis",
        "-model", str((root / ptr["model"]).resolve()),
        "-config", str((root / ptr["analysis_config"]).resolve()),
        "-override-config", overrides,
    ]  # fmt: skip


class Engine:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._ptr_text = ""
        self._version = ""
        self._open: dict[str, queue.Queue] = {}
        self._ids = itertools.count(1)
        self.starts = 0

    # -- process ---------------------------------------------------------------------------
    @property
    def version(self) -> str:
        return self._version

    def _pointer_text(self) -> str:
        cur = self.root / "engine" / "current"
        try:
            return cur.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise EngineError("no engine yet: run tools/update.ps1 first") from None

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _ensure(self) -> None:
        """Start the engine, or restart it after a crash or an update. Holds self._lock."""
        text = self._pointer_text()
        if self._proc is not None and not self._alive():
            self._proc = None  # it died: end the queries it had, then start afresh
            self._fail_all()
        if self._alive() and (text == self._ptr_text or self._open):
            return
        if self._alive():
            log.info("engine/current changed: restarting the engine")
            self._stop_proc()
        ptr = json.loads(text)
        cmd = command(self.root, ptr)
        cwd = (self.root / ptr["katago"]).parent
        proc = katago._spawn(cmd, cwd)
        self._proc, self._ptr_text, self._version = proc, text, version_key(ptr)
        self.starts += 1
        log.info("engine started (pid %s, %s)", proc.pid, self._version)
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        threading.Thread(target=self._drain, args=(proc,), daemon=True).start()

    def start(self) -> None:
        with self._lock:
            self._ensure()

    def _stop_proc(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
            proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait(timeout=10)

    def close(self) -> None:
        with self._lock:
            self._stop_proc()
            self._fail_all()

    def _drain(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:
            if "error" in line.lower():
                log.warning("engine: %s", line.strip()[:300])

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            q = self._open.get(str(msg.get("id", "")))
            if q is not None:
                q.put(msg)
            elif "warning" not in msg:
                log.debug("engine answer for no open query: %s", line[:200])
        log.warning("engine stopped (exit %s)", proc.wait())
        with self._lock:
            if self._proc is proc:
                self._proc = None
            if self._proc is None:
                self._fail_all()

    def _fail_all(self) -> None:
        for q in self._open.values():
            q.put(STOP)

    # -- queries ---------------------------------------------------------------------------
    def submit(self, query: dict) -> tuple[str, queue.Queue]:
        """Send one query; its answers (dicts) come on the returned queue, then STOP if the
        engine dies. Call done(id) when finished with it."""
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._ensure()
            qid = f"q{next(self._ids)}"
            self._open[qid] = q
            try:
                self._proc.stdin.write(json.dumps({**query, "id": qid}) + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                self._open.pop(qid, None)
                raise EngineError("the engine stopped while taking a query") from None
        return qid, q

    def done(self, qid: str) -> None:
        with self._lock:
            self._open.pop(qid, None)

    def terminate(self, qid: str) -> None:
        """Ask KataGo to stop working on a query we gave up on."""
        with self._lock:
            if not self._alive():
                return
            msg = {"id": f"stop-{qid}", "action": "terminate", "terminateId": qid}
            try:
                self._proc.stdin.write(json.dumps(msg) + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError):
                pass

    @staticmethod
    def _next(q: queue.Queue, timeout: float, cancel: threading.Event | None):
        """The next message on a query's queue; queue.Empty after `timeout` seconds."""
        if cancel is None:
            return q.get(timeout=timeout)
        waited = 0.0
        while True:
            if cancel.is_set():
                raise Cancelled("a newer position was asked for")
            try:
                return q.get(timeout=min(CANCEL_POLL, timeout - waited))
            except queue.Empty:
                waited += CANCEL_POLL
                if waited >= timeout:
                    raise

    def answers(
        self, query: dict, count: int, timeout: float, cancel: threading.Event | None = None
    ):
        """Yield `count` answers to one query (one per analysed turn), final ones only. Setting
        `cancel` stops the query in KataGo and raises Cancelled."""
        qid, q = self.submit(query)
        try:
            got = 0
            while got < count:
                try:
                    msg = self._next(q, timeout, cancel)
                except Cancelled:
                    self.terminate(qid)
                    raise
                except queue.Empty:
                    self.terminate(qid)  # else KataGo keeps working on it beside the next try
                    raise EngineError(f"no answer from the engine within {timeout:.0f} s") from None
                if msg is STOP:
                    raise EngineError("the engine stopped during the analysis")
                if "error" in msg:
                    raise EngineError(f"the engine refused the query: {msg['error']}")
                if "warning" in msg or msg.get("isDuringSearch"):
                    continue
                got += 1
                yield msg
        finally:
            self.done(qid)
