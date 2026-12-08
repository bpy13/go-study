"""Read the game records under games/ (SGF, read-only) with sgfmill.

Nothing outside the games folder is ever opened: every record id is a path relative to it,
resolved and checked to stay inside it. Records that cannot be read are listed with a reason.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from sgfmill import sgf

COLUMNS = "ABCDEFGHJKLMNOPQRST"
MAX_SIZE = 19
MAX_BYTES = 2_000_000  # an SGF this large is not a game record
# SGF RU values to KataGo rule names; anything else is read as Japanese, the common default.
RULES = {
    "japanese": "japanese",
    "jp": "japanese",
    "chinese": "chinese",
    "cn": "chinese",
    "korean": "korean",
    "kr": "korean",
    "aga": "aga",
    "nz": "new-zealand",
    "new zealand": "new-zealand",
    "new-zealand": "new-zealand",
    "tromp-taylor": "tromp-taylor",
    "tt": "tromp-taylor",
}


class RecordError(Exception):
    """A record cannot be read or is not inside the games folder."""


@dataclass
class Game:
    id: str
    size: int
    komi: float
    rules: str
    handicap: int
    setup: dict[str, list[str]]  # {"B": [...], "W": [...]} stones placed before the first move
    moves: list[tuple[str, str]]  # [("B", "Q16"), ("W", "pass"), ...]
    black: str = ""
    white: str = ""
    result: str = ""
    date: str = ""
    name: str = ""
    sha256: str = ""
    bytes: int = 0
    first_player: str = "B"

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "date": self.date,
            "black": self.black,
            "white": self.white,
            "result": self.result,
            "size": self.size,
            "komi": self.komi,
            "rules": self.rules,
            "handicap": self.handicap,
            "moves": len(self.moves),
            "bytes": self.bytes,
        }

    def detail(self) -> dict:
        d = self.summary()
        d["setup"] = self.setup
        d["first_player"] = self.first_player
        d["move_list"] = [list(m) for m in self.moves]
        return d


def point(size: int, rc: tuple[int, int] | None) -> str:
    """sgfmill (row, col), row 0 at the bottom, to a GTP point like "Q16"; None is a pass."""
    if rc is None:
        return "pass"
    row, col = rc
    return f"{COLUMNS[col]}{row + 1}"


def initials(name: str) -> str:
    """ "Some Player" -> "S.P." for logs, so no full name is ever written to a log."""
    parts = [p for p in name.replace(",", " ").split() if p]
    return "".join(p[0].upper() + "." for p in parts) or "?"


def safe_path(games_dir: Path, rel: str) -> Path:
    """The record file for a record id, or RecordError if it would leave the games folder."""
    root = games_dir.resolve()
    if not rel or "\x00" in rel or rel.startswith(("/", "\\")) or ":" in rel:
        raise RecordError("not a record id")
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or path == root:
        raise RecordError("not a record id")
    if path.suffix.lower() != ".sgf" or not path.is_file():
        raise RecordError("no such record")
    return path


def _text(root, ident: str) -> str:
    try:
        return root.get(ident).strip() if root.has_property(ident) else ""
    except (ValueError, KeyError):
        return ""


def _rules(root) -> str:
    ru = _text(root, "RU").lower()
    return RULES.get(ru, "japanese")


def parse(data: bytes, rel: str = "") -> Game:
    """Parse one SGF record; RecordError with a reason if it is not a game we can review."""
    if len(data) > MAX_BYTES:
        raise RecordError("file too large for a game record")
    try:
        game = sgf.Sgf_game.from_bytes(data)
    except ValueError as e:
        raise RecordError(f"not a readable SGF file ({e})") from None
    size = game.get_size()
    if not 2 <= size <= MAX_SIZE:
        raise RecordError(f"board size {size} is not supported (up to {MAX_SIZE})")
    root = game.get_root()
    rules = _rules(root)
    try:
        komi = float(game.get_komi())
    except ValueError:
        komi = 0.0
    if not root.has_property("KM"):
        komi = 6.5 if rules in ("japanese", "korean") else 7.5
    try:
        handicap = int(game.get_handicap() or 0)
    except ValueError:
        handicap = 0
    setup = {"B": [], "W": []}
    blacks, whites, empties = root.get_setup_stones()
    for colour, pts in (("B", blacks), ("W", whites)):
        setup[colour] = sorted(point(size, p) for p in pts)
    if empties:
        raise RecordError("the starting position removes stones, which is not supported")
    moves: list[tuple[str, str]] = []
    try:
        sequence = game.get_main_sequence()
    except ValueError as e:
        raise RecordError(f"broken move list ({e})") from None
    for node in sequence[1:]:
        if node.has_setup_stones():
            raise RecordError("stones are added after the start, which is not supported")
        try:
            colour, rc = node.get_move()
        except ValueError as e:
            raise RecordError(f"broken move ({e})") from None
        if colour is None:
            continue
        moves.append(("B" if colour == "b" else "W", point(size, rc)))
    first = moves[0][0] if moves else ("W" if handicap >= 2 or setup["B"] else "B")
    if root.has_property("PL"):
        pl = _text(root, "PL").upper()
        if not moves and pl in ("B", "W"):
            first = pl
    return Game(
        id=rel,
        size=size,
        komi=komi,
        rules=rules,
        handicap=handicap,
        setup=setup,
        moves=moves,
        black=_text(root, "PB"),
        white=_text(root, "PW"),
        result=_text(root, "RE"),
        date=_text(root, "DT"),
        name=_text(root, "GN") or Path(rel).stem,
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        first_player=first,
    )


def load(games_dir: Path, rel: str) -> Game:
    path = safe_path(games_dir, rel)
    return parse(path.read_bytes(), rel)


class Library:
    """The records under games/, re-read only when a file's size or time changes."""

    def __init__(self, games_dir: Path):
        self.games_dir = games_dir
        self._seen: dict[str, tuple[tuple[int, int], Game | str]] = {}

    def _files(self):
        root = self.games_dir.resolve()
        if not root.is_dir():
            return
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() != ".sgf" or not path.is_file():
                continue
            real = path.resolve()
            if not real.is_relative_to(root):
                continue  # a link that points out of games/: never read
            yield path.relative_to(root).as_posix(), real

    def scan(self) -> tuple[list[Game], list[dict]]:
        games, broken, seen = [], [], {}
        for rel, path in self._files():
            st = path.stat()
            key = (st.st_size, st.st_mtime_ns)
            old = self._seen.get(rel)
            if old and old[0] == key:
                item = old[1]
            else:
                try:
                    item = parse(path.read_bytes(), rel)
                except RecordError as e:
                    item = str(e)
                except OSError as e:
                    item = f"cannot read the file ({e.strerror})"
            seen[rel] = (key, item)
            if isinstance(item, Game):
                games.append(item)
            else:
                broken.append({"id": rel, "reason": item})
        self._seen = seen
        games.sort(key=lambda g: (g.date, g.id), reverse=True)
        return games, broken

    def get(self, rel: str) -> Game:
        path = safe_path(self.games_dir, rel)
        st = path.stat()
        old = self._seen.get(rel)
        if old and old[0] == (st.st_size, st.st_mtime_ns) and isinstance(old[1], Game):
            return old[1]
        return parse(path.read_bytes(), rel)


def safe_name(name: str) -> str:
    """A file name for an uploaded record: letters, digits, space, dot, dash, underscore; ends .sgf."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if base.lower().endswith(".sgf"):
        base = base[:-4]
    base = "".join(c if (c.isalnum() or c in " ._-") else "_" for c in base)
    base = base.strip(" ._-")[:80]
    return (base or "game") + ".sgf"


def save_upload(games_dir: Path, name: str, data: bytes) -> tuple[str, bool]:
    """Check that `data` parses as a record, then save it in games/ under a safe, unused name.

    Returns (record id, already_there). A record with the same content is not saved twice.
    Raises RecordError (with the reason) if the data is not a record we can review.
    """
    game = parse(data, "")  # RecordError if too large or unreadable
    if not game.moves and not game.setup["B"] and not game.setup["W"]:
        raise RecordError("the record has no moves")
    games_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    root = games_dir.resolve()
    for path in sorted(root.glob("*.sgf")):
        try:
            if (
                path.stat().st_size == len(data)
                and hashlib.sha256(path.read_bytes()).hexdigest() == digest
            ):
                return path.name, True
        except OSError:
            continue
    stem = safe_name(name)[:-4]
    for n in range(1, 1000):
        target = root / (f"{stem}.sgf" if n == 1 else f"{stem}-{n}.sgf")
        try:
            with open(target, "xb") as f:  # "x": never overwrite an existing record
                f.write(data)
        except FileExistsError:
            continue
        return target.name, False
    raise RecordError("too many records with this name")
