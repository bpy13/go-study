"""Scan every git-tracked file for personal details (this repository is public)."""

import getpass
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWLIST = Path(__file__).with_name("personal_allowlist.txt")

PATTERNS = {
    "Windows user path": re.compile(r"(?i)[\\/]Users[\\/]+(?!<|%|\.\.\.|\{|\$|Public\b|Default\b)[\w.-]+"),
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


def user_names() -> set[str]:
    names = {getpass.getuser(), os.environ.get("USERNAME", ""), Path.home().name}
    return {n for n in names if len(n) >= 3}


def scan_text(path: str, text: str, allow: list[tuple[str, re.Pattern]]) -> list[str]:
    problems = []
    names = [re.compile(rf"\b{re.escape(n)}\b") for n in user_names()]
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
    for bad in ("host 192.168" + ".1.20", "a" + "@b.example", "x.tail1234.ts" + ".net", "C:\\" + "Users" + "\\someone\\x",
                "key=" + "a1b2c3d4" * 4):
        assert scan_text("x.txt", bad, allow), bad
    assert not scan_text("x.txt", r"%USERPROFILE%\games and C:\Users\<name>", allow)
