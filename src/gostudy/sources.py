"""The only download sources the updater may use (decision D6), and what it reads from them.

KataGo releases come from github.com/lightvector/KataGo, networks from katagotraining.org,
the KaTrain release number from PyPI (pip downloads the package itself).
Every request is HTTPS to an allowed host and path; redirects may only lead to GitHub's own
release-asset hosts. Nothing else is ever fetched.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

USER_AGENT = "go-study-updater"
RELEASES_URL = "https://api.github.com/repos/lightvector/KataGo/releases?per_page=10"
NETWORKS_URL = "https://katagotraining.org/api/networks/?format=json"

# (host, path prefix) pairs a request may start at.
ALLOWED = (
    ("api.github.com", "/repos/lightvector/KataGo/"),
    ("github.com", "/lightvector/KataGo/releases/download/"),
    ("katagotraining.org", "/api/networks/"),
    ("media.katagotraining.org", "/uploaded/networks/"),
    ("pypi.org", "/pypi/katrain/"),  # the KaTrain release number; pip fetches the package
)
# GitHub serves release files from these hosts after a redirect from github.com.
REDIRECT_HOSTS = {
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
}

# Windows builds that run with the NVIDIA driver alone (D6). CUDA and TensorRT builds need
# CUDA, cuDNN or TensorRT libraries installed system-wide; Eigen is CPU only; OpenVINO is for
# Intel and ROCm for AMD hardware; "+bs50" builds are for boards up to 50x50 and are slower.
BACKENDS = {
    "opencl": {
        "asset": re.compile(r"^katago-(v\d+(?:\.\d+)*)-opencl-windows-x64\.zip$"),
        "overrides": "",
    },
    "directml": {
        "asset": re.compile(r"^katago-(v\d+(?:\.\d+)*)-onnx[\d.]*-directml-windows-x64\.zip$"),
        "overrides": "onnxProvider=directml",
    },
}

# Which network sizes are worth trying: those whose best rated network is within this many
# log-gamma points (about 174 Elo each) of the strongest size, and whose file is not huge.
SIZE_WINDOW = 4.0
MAX_NETWORK_BYTES = 400_000_000
MIN_RATING_GAMES = 1000


class SourceError(Exception):
    """A source refused, failed, or sent something that does not check out."""


def check_url(url: str, redirect: bool = False) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise SourceError(f"not HTTPS: {url}")
    host = (parts.hostname or "").lower()
    if redirect and host in REDIRECT_HOSTS:
        return
    for allowed_host, prefix in ALLOWED:
        if host == allowed_host and parts.path.startswith(prefix):
            return
    raise SourceError(f"not an allowed source: {url}")


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl, redirect=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    """Real HTTPS access, limited to the allowed sources."""

    def __init__(self, timeout: float = 60):
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_CheckedRedirect())

    def _open(self, url: str):
        check_url(url)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        return self._opener.open(req, timeout=self.timeout)

    def get_json(self, url: str):
        with self._open(url) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def download(self, url: str, dest: Path) -> None:
        with self._open(url) as resp, open(dest, "wb") as out:
            while chunk := resp.read(1 << 20):
                out.write(chunk)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_checked(http, url: str, dest: Path, size: int | None, sha256: str | None) -> None:
    """Download to dest, checking size and checksum where the source gives them."""
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    try:
        http.download(url, part)
        got = part.stat().st_size
        if size is not None and got != size:
            raise SourceError(f"size mismatch for {url}: expected {size}, got {got}")
        if sha256 is not None and sha256_of(part) != sha256.lower():
            raise SourceError(f"checksum mismatch for {url}")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def version_tuple(tag: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", tag))


@dataclass(frozen=True)
class Build:
    release: str  # e.g. "v1.18.1"
    backend: str  # key of BACKENDS
    url: str
    size: int | None
    sha256: str | None

    @property
    def name(self) -> str:
        return f"{self.release}-{self.backend}"


def latest_builds(releases: list[dict]) -> dict[str, Build]:
    """For each backend, the newest published release that has a Windows build of it.

    A release may ship only some backends (v1.18.2 shipped CUDA builds only), so each backend
    takes its own newest release.
    """
    found: dict[str, Build] = {}
    ordered = sorted(
        (r for r in releases if not r.get("draft") and not r.get("prerelease")),
        key=lambda r: version_tuple(r["tag_name"]),
        reverse=True,
    )
    for rel in ordered:
        for asset in rel.get("assets", []):
            for backend, spec in BACKENDS.items():
                if backend in found or not spec["asset"].match(asset["name"]):
                    continue
                digest = asset.get("digest") or ""
                found[backend] = Build(
                    release=rel["tag_name"],
                    backend=backend,
                    url=asset["browser_download_url"],
                    size=asset.get("size"),
                    sha256=digest.split(":", 1)[1] if digest.startswith("sha256:") else None,
                )
    return found


@dataclass(frozen=True)
class Network:
    name: str
    size: str  # network_size, e.g. "b28c512nbt"
    url: str
    bytes: int | None
    sha256: str | None
    strength: float  # log-gamma lower confidence bound
    created: str

    @property
    def elo(self) -> float:
        return self.strength * 400 / 2.302585092994046


def all_networks(http) -> list[dict]:
    url, out = NETWORKS_URL, []
    for _ in range(500):
        page = http.get_json(url)
        out.extend(page.get("results", []))
        url = page.get("next")
        if not url:
            return out
    raise SourceError("networks list did not end after 500 pages")


def best_networks(networks: list[dict]) -> dict[str, Network]:
    """The newest strongest (by lower confidence bound) rated network of each size."""
    best: dict[str, Network] = {}
    for n in networks:
        lower = n.get("log_gamma_lower_confidence")
        if (
            n.get("is_random")
            or lower is None
            or (n.get("log_gamma_game_count") or 0) < MIN_RATING_GAMES
            or not n.get("model_file")
        ):
            continue
        net = Network(
            name=n["name"],
            size=n["network_size"],
            url=n["model_file"],
            bytes=n.get("model_file_bytes"),
            sha256=n.get("model_file_sha256"),
            strength=float(lower),
            created=n.get("created_at") or "",
        )
        cur = best.get(net.size)
        if cur is None or (net.strength, net.created) > (cur.strength, cur.created):
            best[net.size] = net
    return best


def sizes_worth_trying(best: dict[str, Network]) -> list[Network]:
    """Sizes within SIZE_WINDOW of the strongest and not over MAX_NETWORK_BYTES, strongest first."""
    if not best:
        return []
    top = max(n.strength for n in best.values())
    picked = [
        n
        for n in best.values()
        if top - n.strength <= SIZE_WINDOW and (n.bytes or 0) <= MAX_NETWORK_BYTES
    ]
    return sorted(picked, key=lambda n: -n.strength)
