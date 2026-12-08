"""Scan every git-tracked file for personal details (this repository is public)."""

import getpass
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWLIST = Path(__file__).with_name("personal_allowlist.txt")

PATTERNS = {
    "Windows user path": re.compile(
        r"(?i)[\\/]Users[\\/]+(?!<|%|\.\.\.|\{|\$|Public\b|Default\b)[\w.-]+"
    ),
    "home path": re.compile(r"(?i)/home/(?!<|%|\.\.\.|\{|\$)[\w.-]+"),
    "email address": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"),
    "private link": re.compile(r"(?i)[\w.-]*\.ts\.net\b|\b[\w-]+\.local(?![\w.])|[.]internal\b"),
    "LAN address": re.compile(
        r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
    ),
    "token-like string": re.compile(r"(?<![A-Za-z0-9+_])[A-Za-z0-9+_]{24,}(?![A-Za-z0-9+_])"),
}
# Strings of 24+ letters only (long identifiers, words) are not tokens: need a digit mixed in.
TOKEN_NEEDS_DIGIT = re.compile(r"\d")


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    return [p for p in out.split("\0") if p]


def load_allowlist() -> list[tuple[str, re.Pattern]]:
    entries = []
    for line in ALLOWLIST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        path, regex, reason = (x.strip() for x in line.split("|", 2))
        assert reason, f"allow-list entry needs a reason: {line}"
        entries.append((path, re.compile(regex)))
    return entries


GENERIC_ACCOUNTS = {
    "runner",
    "root",
    "user",
    "admin",
    "administrator",
    "ubuntu",
    "codespace",
    "vscode",
}


def user_names() -> set[str]:
    """Names of the current PC user to search for as bare words.

    A generic account name (runner, root, user, admin, administrator, ubuntu, codespace, vscode;
    e.g. "runner" on GitHub Actions) or a name under 4 letters is skipped: it is a common word,
    not a personal detail. Paths such as Users/<name> or /home/<name> are caught by their own
    patterns whatever the name.
    """
    names = {getpass.getuser(), os.environ.get("USERNAME", ""), Path.home().name}
    return {n for n in names if len(n) >= 4 and n.lower() not in GENERIC_ACCOUNTS}


def owner_names() -> set[str]:
    """The owner's first name(s), read from `local.json` (key `owner_first_name`, a string or a list)
    or the environment variable GOSTUDY_OWNER_NAME (comma-separated). Never written in the repo."""
    names: set[str] = set()
    try:
        value = json.loads((ROOT / "local.json").read_text(encoding="utf-8")).get(
            "owner_first_name", []
        )
        names.update([value] if isinstance(value, str) else list(value))
    except (OSError, ValueError, AttributeError):
        pass
    names.update(os.environ.get("GOSTUDY_OWNER_NAME", "").split(","))
    return {n.strip() for n in names if n.strip()}


def scan_text(path: str, text: str, allow: list[tuple[str, re.Pattern]]) -> list[str]:
    problems = []
    names = [re.compile(rf"\b{re.escape(n)}\b") for n in user_names()]
    owners = [re.compile(rf"(?i)\b{re.escape(n)}\b") for n in owner_names()]
    is_fixture = path.startswith("tests/fixtures/")
    for no, line in enumerate(text.splitlines(), 1):
        hits = []
        for label, pat in PATTERNS.items():
            if label == "token-like string" and is_fixture:
                continue
            for m in pat.finditer(line):
                if label == "token-like string" and not TOKEN_NEEDS_DIGIT.search(m.group()):
                    continue
                hits.append((label, m.group()))
        for pat in names:
            for m in pat.finditer(line):
                hits.append(("Windows user name", m.group()))
        for pat in owners:
            for m in pat.finditer(line):
                hits.append(("owner's first name", m.group()))
        for label, found in hits:
            if any(p == path and rx.search(found) for p, rx in allow):
                continue
            problems.append(f"{path}:{no}: {label}: {found}")
    return problems


def scan_repo() -> list[str]:
    allow = load_allowlist()
    problems = []
    for path in tracked_files():
        if path.lower().endswith(".sgf"):
            problems.append(f"{path}: game record (.sgf) is tracked")
            continue
        full = ROOT / path
        if not full.is_file():
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        problems += scan_text(path, text, allow)
    return problems


def test_no_personal_details_in_tracked_files():
    problems = scan_repo()
    assert not problems, "personal details found:\n" + "\n".join(problems)


def test_scan_catches_planted_values():
    allow: list = []
    for bad in (
        "host 192.168" + ".1.20",
        "a" + "@b.example",
        "x.tail1234.ts" + ".net",
        "C:\\" + "Users" + "\\someone\\x",
        "key=" + "a1b2c3d4" * 4,
    ):
        assert scan_text("x.txt", bad, allow), bad
    assert not scan_text("x.txt", r"%USERPROFILE%\games and C:\Users\<name>", allow)


def test_user_path_fails_under_any_user_name():
    for name in ("runner", "someone"):
        assert scan_text("x.txt", "C:\\" + "Users" + "\\" + name + "\\x", [])
        assert scan_text("x.txt", "/" + "home/" + name + "/x", [])
        assert scan_text("x.txt", "/" + "Users/" + name, [])


def test_generic_user_name_word_passes(monkeypatch):
    monkeypatch.setattr(getpass, "getuser", lambda: "runner")
    monkeypatch.setenv("USERNAME", "runner")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/x/runner")))
    assert user_names() == set()
    assert not scan_text("x.txt", "the runner starts the job", [])


def test_bare_real_user_name_fails(monkeypatch):
    monkeypatch.setattr(getpass, "getuser", lambda: "alexander")
    monkeypatch.setenv("USERNAME", "alexander")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/x/alexander")))
    assert scan_text("x.txt", "written by alexander", [])


def test_owner_name_rule(monkeypatch):
    monkeypatch.setenv("GOSTUDY_OWNER_NAME", "Zed")
    assert scan_text("x.txt", "written by zed", [])
    assert not scan_text("x.txt", "zedlike", [])


def test_owner_name_rule_status():
    if not owner_names():
        print(
            "owner first-name rule SKIPPED: no local.json owner_first_name and no GOSTUDY_OWNER_NAME"
        )
