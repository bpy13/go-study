"""The updater against a fake release server and a fake engine (tests/fakes/fake_katago.py)."""

import hashlib
import io
import json
import sys
import urllib.error
import zipfile
from pathlib import Path

import pytest

from gostudy import katago, katrain, sources, update

FAKE_ENGINE = Path(__file__).with_name("fakes") / "fake_katago.py"
GH = "https://github.com/lightvector/KataGo/releases/download"
MEDIA = "https://media.katagotraining.org/uploaded/networks/models/kata1"


def build_zip(behavior: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("katago.py", FAKE_ENGINE.read_text())
        z.writestr("behavior.json", json.dumps(behavior))
        z.writestr("default_gtp.cfg", "")
        z.writestr("analysis_example.cfg", "")
    return buf.getvalue()


class FakeServer:
    """Stands in for GitHub and katagotraining.org. Every URL still goes through check_url."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.releases: list[dict] = []
        self.networks: list[dict] = []
        self.down = False
        self.corrupt: set[str] = set()
        self.fetched: list[str] = []

    def add_release(self, tag: str, builds: dict[str, dict]):
        assets = []
        names = {
            "opencl": f"katago-{tag}-opencl-windows-x64.zip",
            "directml": f"katago-{tag}-onnx1.24.4-directml-windows-x64.zip",
            "cuda": f"katago-{tag}-cuda13.2-cudnn9.24.0-windows-x64.zip",
        }
        for backend, behavior in builds.items():
            data = build_zip(behavior)
            url = f"{GH}/{tag}/{names[backend]}"
            self.files[url] = data
            assets.append(
                {
                    "name": names[backend],
                    "size": len(data),
                    "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                    "browser_download_url": url,
                }
            )
        self.releases.insert(
            0, {"tag_name": tag, "draft": False, "prerelease": False, "assets": assets}
        )

    def add_network(self, name: str, size: str, strength: float, created: str):
        data = f"fake network {name}".encode()
        url = f"{MEDIA}/{name}.bin.gz"
        self.files[url] = data
        self.networks.insert(
            0,
            {
                "name": name,
                "network_size": size,
                "is_random": False,
                "model_file": url,
                "model_file_bytes": len(data),
                "model_file_sha256": hashlib.sha256(data).hexdigest(),
                "log_gamma_lower_confidence": strength,
                "log_gamma_game_count": 4000,
                "created_at": created,
            },
        )

    def _check(self, url):
        sources.check_url(url)
        self.fetched.append(url)
        if self.down:
            raise urllib.error.URLError("network is unreachable")

    def get_json(self, url):
        self._check(url)
        if url == "https://pypi.org/pypi/katrain/json":
            return {"info": {"version": "1.0.0"}}
        if url == sources.RELEASES_URL:
            return json.loads(json.dumps(self.releases))
        if url == sources.NETWORKS_URL:  # two pages, as the real list is paged
            half = len(self.networks) // 2
            return {"results": self.networks[:half], "next": sources.NETWORKS_URL + "&page=2"}
        if url == sources.NETWORKS_URL + "&page=2":
            return {"results": self.networks[len(self.networks) // 2 :], "next": None}
        raise urllib.error.HTTPError(url, 404, "not found", {}, None)

    def download(self, url, dest):
        self._check(url)
        data = self.files[url]
        dest.write_bytes(bytes([data[0] ^ 1]) + data[1:] if url in self.corrupt else data)


@pytest.fixture
def server():
    s = FakeServer()
    s.add_release("v1.0.0", {"opencl": {"vps": 900}, "directml": {"vps": 200}})
    s.add_network("kata1-big-s1", "big", 84.0, "2026-01-01")
    s.add_network("kata1-mid-s1", "mid", 81.5, "2026-01-01")
    s.add_network("kata1-old-s1", "old", 70.0, "2020-01-01")
    return s


def state(root: Path):
    p = update.Paths(root)
    return update.read_json(p.current), update.read_json(p.previous)


def first_install(root, server):
    # The big network is too slow on this "PC": the strongest one reaching the floor wins.
    big_slow = {"vps": 900, "vps_by_model": {"kata1-big": 300}}
    server.releases.clear()
    server.add_release("v1.0.0", {"opencl": big_slow, "directml": {"vps": 200}})
    assert update.run(root, server) == 0


def test_first_install_chooses_by_benchmark(tmp_path, server):
    first_install(tmp_path, server)
    cur, prev = state(tmp_path)
    assert cur["build"] == "v1.0.0-opencl"
    assert cur["network"] == "kata1-mid-s1"
    assert cur["threads"] == 24 and cur["visits_per_s"] == 920.0
    assert prev is None
    assert (tmp_path / cur["katago"]).exists() and (tmp_path / cur["model"]).exists()
    engine = tmp_path / "engine"
    # the loser build and networks are deleted; the old size was never fetched
    assert not (engine / "v1.0.0-directml").exists()
    assert [f.name for f in (engine / "networks").iterdir()] == ["kata1-mid-s1.bin.gz"]
    assert not any("kata1-old" in u for u in server.fetched)
    choice = json.loads((engine / "choice.json").read_text())
    assert choice["chosen"]["network"] == "kata1-mid-s1"
    assert len(choice["results"]) == 4 and choice["disk_mb"] >= 0
    report = (tmp_path / "docs/study-results/engine-benchmark.md").read_text()
    assert "**Chosen:** v1.0.0-opencl with kata1-mid-s1" in report
    assert "update.log" not in report
    assert (tmp_path / "logs/update.log").read_text().count("switched") == 1


def test_nothing_new_changes_nothing(tmp_path, server):
    first_install(tmp_path, server)
    before = state(tmp_path)
    assert update.run(tmp_path, server) == 0
    assert state(tmp_path) == before
    assert "up to date" in (tmp_path / "logs/update.log").read_text()


def test_newer_release_passes_and_switches_keeping_one_previous(tmp_path, server):
    first_install(tmp_path, server)
    server.add_release("v1.1.0", {"opencl": {"vps": 950}})
    assert update.run(tmp_path, server) == 0
    cur, prev = state(tmp_path)
    assert (cur["build"], prev["build"]) == ("v1.1.0-opencl", "v1.0.0-opencl")
    server.add_release("v1.2.0", {"opencl": {"vps": 960}})
    assert update.run(tmp_path, server) == 0
    cur, prev = state(tmp_path)
    assert (cur["build"], prev["build"]) == ("v1.2.0-opencl", "v1.1.0-opencl")
    builds = sorted(
        d.name for d in (tmp_path / "engine").iterdir() if (d / update.BUILD_MARK).exists()
    )
    assert builds == ["v1.1.0-opencl", "v1.2.0-opencl"]


def test_newer_network_of_same_size_switches(tmp_path, server):
    first_install(tmp_path, server)
    server.add_network("kata1-mid-s2", "mid", 82.0, "2026-02-01")
    server.add_network("kata1-other-s9", "other", 90.0, "2026-02-01")  # other size: ignored
    assert update.run(tmp_path, server) == 0
    cur, prev = state(tmp_path)
    assert (cur["network"], prev["network"]) == ("kata1-mid-s2", "kata1-mid-s1")
    assert cur["build"] == prev["build"] == "v1.0.0-opencl"


@pytest.mark.parametrize(
    "behavior",
    [{"bench_exit": 1}, {"winrate": 0.99}, {"move": "Q16"}, {"move": "pass"}],
    ids=["benchmark-fails", "insane-winrate", "occupied-move", "pass-move"],
)
def test_newer_release_failing_its_test_changes_nothing(tmp_path, server, behavior):
    first_install(tmp_path, server)
    before = state(tmp_path)
    server.add_release("v1.1.0", {"opencl": behavior})
    assert update.run(tmp_path, server) == 1
    assert state(tmp_path) == before
    assert not (tmp_path / "engine/v1.1.0-opencl").exists()
    assert "update failed, nothing changed" in (tmp_path / "logs/update.log").read_text()


def test_checksum_mismatch_changes_nothing(tmp_path, server):
    first_install(tmp_path, server)
    before = state(tmp_path)
    server.add_release("v1.1.0", {"opencl": {}})
    server.corrupt.add(server.releases[0]["assets"][0]["browser_download_url"])
    assert update.run(tmp_path, server) == 1
    assert state(tmp_path) == before
    assert "checksum mismatch" in (tmp_path / "logs/update.log").read_text()


def test_network_error_changes_nothing(tmp_path, server):
    first_install(tmp_path, server)
    before = state(tmp_path)
    server.add_release("v1.1.0", {"opencl": {}})
    server.down = True
    assert update.run(tmp_path, server) == 1
    assert state(tmp_path) == before


def test_network_error_on_first_install_leaves_nothing(tmp_path, server):
    server.down = True
    assert update.run(tmp_path, server) == 1
    assert state(tmp_path) == (None, None)


def test_rollback_switches_back_and_is_not_undone(tmp_path, server):
    first_install(tmp_path, server)
    server.add_release("v1.1.0", {"opencl": {}})
    assert update.run(tmp_path, server) == 0
    assert update.run(tmp_path, server, mode="rollback") == 0
    cur, prev = state(tmp_path)
    assert (cur["build"], prev["build"]) == ("v1.0.0-opencl", "v1.1.0-opencl")
    assert (tmp_path / cur["katago"]).exists()
    # the weekly run does not switch to the version rolled back from
    assert update.run(tmp_path, server) == 0
    assert state(tmp_path)[0]["build"] == "v1.0.0-opencl"


def test_rollback_without_previous_fails(tmp_path, server):
    first_install(tmp_path, server)
    assert update.run(tmp_path, server, mode="rollback") == 1


def test_second_run_while_locked_does_nothing(tmp_path, server):
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine/.update.lock").write_text("1")
    assert update.run(tmp_path, server) == 2
    assert state(tmp_path) == (None, None)


# ---------------------------------------------------------------- pieces


@pytest.mark.parametrize(
    "url",
    [
        "http://api.github.com/repos/lightvector/KataGo/releases",
        "https://api.github.com/repos/someone/else/releases",
        "https://example.com/katago.zip",
        "https://objects.githubusercontent.com/x.zip",  # only after a redirect
        "https://katagotraining.org/accounts/login/",
    ],
)
def test_only_allowed_sources(url):
    with pytest.raises(sources.SourceError):
        sources.check_url(url)


def test_allowed_sources_and_redirects():
    sources.check_url(sources.RELEASES_URL)
    sources.check_url(sources.NETWORKS_URL)
    sources.check_url(f"{GH}/v1.18.1/katago-v1.18.1-opencl-windows-x64.zip")
    sources.check_url(f"{MEDIA}/kata1-b28c512nbt.bin.gz")
    sources.check_url("https://release-assets.githubusercontent.com/x", redirect=True)
    with pytest.raises(sources.SourceError):
        sources.check_url("https://evil.example/x", redirect=True)


def test_each_backend_takes_its_own_newest_release():
    s = FakeServer()
    s.add_release("v1.18.1", {"opencl": {}, "directml": {}, "cuda": {}})
    s.add_release("v1.18.2", {"cuda": {}})  # a CUDA-only patch release
    found = sources.latest_builds(s.releases)
    assert {k: b.release for k, b in found.items()} == {"opencl": "v1.18.1", "directml": "v1.18.1"}


def test_wide_board_and_other_builds_are_not_candidates():
    rel = [
        {
            "tag_name": "v1.0",
            "assets": [
                {"name": "katago-v1.0-opencl-windows-x64+bs50.zip", "browser_download_url": "u"},
                {"name": "katago-v1.0-opencl-linux-x64.zip", "browser_download_url": "u"},
                {"name": "katago-v1.0-eigen-windows-x64.zip", "browser_download_url": "u"},
                {
                    "name": "katago-v1.0-trt10.9.0-cuda12.8-windows-x64.zip",
                    "browser_download_url": "u",
                },
            ],
        }
    ]
    assert sources.latest_builds(rel) == {}


def test_sizes_worth_trying(server):
    server.add_network("kata1-huge-s1", "huge", 83.9, "2026-01-01")
    server.networks[0]["model_file_bytes"] = 900_000_000
    server.add_network("kata1-mid-s0", "mid", 80.0, "2026-03-01")  # newer but weaker
    best = sources.best_networks(server.networks)
    assert best["mid"].name == "kata1-mid-s1"
    assert [n.size for n in sources.sizes_worth_trying(best)] == ["big", "mid"]


def test_parse_real_benchmark_output():
    text = (
        "numSearchThreads =  8: 0 / 3 positions, visits/s = -nan(ind) (0.0 secs)      "
        "numSearchThreads =  8: 1 / 3 positions, visits/s = 699.32 (0.3 secs)      "
        "numSearchThreads =  8: 3 / 3 positions, visits/s = 709.38 nnEvals/s = 600.69 "
        "nnBatches/s = 130.43 avgBatchSize = 4.61 (0.9 secs) (EloDiff baseline)\n"
        "numSearchThreads = 16: 3 / 3 positions, visits/s = 794.33 nnEvals/s = 754.93 "
        "nnBatches/s = 77.59 avgBatchSize = 9.73 (0.8 secs) (EloDiff +20)\n"
    )
    res = katago.parse_benchmark(text)
    assert res.by_threads == {8: 709.38, 16: 794.33}
    assert res.best_threads == 16


def test_choose_rule():
    rows = [
        {"passed": True, "visits_per_s": 300, "network_strength": 84},
        {"passed": True, "visits_per_s": 900, "network_strength": 81},
        {"passed": True, "visits_per_s": 1500, "network_strength": 78},
        {"passed": False, "network_strength": 99},
    ]
    assert update.choose(rows)["network_strength"] == 81
    slow = [
        {"passed": True, "visits_per_s": v, "network_strength": s}
        for v, s in [(100, 84), (200, 80)]
    ]
    assert update.choose(slow)["visits_per_s"] == 200
    assert update.choose([{"passed": False}]) is None


# ---------------------------------------------------------------- weekly run with KaTrain


@pytest.fixture
def home(isolated_home):
    (isolated_home / "events").mkdir()
    return isolated_home


class Pypi:
    """Wraps the fake server and adds PyPI's answer."""

    def __init__(self, server, version):
        self.server, self.version = server, version

    def get_json(self, url):
        if url == "https://pypi.org/pypi/katrain/json":
            return {"info": {"version": self.version}}
        return self.server.get_json(url)

    def download(self, url, dest):
        return self.server.download(url, dest)


def test_weekly_run_upgrades_katrain_and_applies_settings(tmp_path, server, home, monkeypatch):
    first_install(tmp_path, server)
    calls = []
    monkeypatch.setattr(katrain, "smoke_test", lambda *a, **k: calls.append("smoke"))
    http = Pypi(server, "2.0.0")
    done = []
    assert (
        katrain.upgrade(tmp_path, http, install=lambda *a: done.append(a), smoke=lambda: None)
        == "upgraded"
    )
    assert done == [("install", "katrain==2.0.0")]
    cfg = json.loads((home / "katrain-config.json").read_text())
    assert cfg["engine"]["backend"] == "custom"
    assert (
        "analysis" in cfg["engine"]["altcommand"] and "kata1-mid-s1" in cfg["engine"]["altcommand"]
    )
    assert cfg["general"]["sgf_load"] == str((tmp_path / "games").resolve())


def test_planted_failing_katrain_release_falls_back(tmp_path, server, home):
    first_install(tmp_path, server)
    done = []

    def boom():
        raise katrain.KaTrainError("exited with code 1")

    with pytest.raises(katrain.KaTrainError, match="failed its start-up test"):
        katrain.upgrade(
            tmp_path, Pypi(server, "2.0.0"), install=lambda *a: done.append(a), smoke=boom
        )
    assert done == [("install", "katrain==2.0.0"), ("install", "katrain==1.0.0")]


def test_katrain_up_to_date_does_nothing(tmp_path, server, home):
    first_install(tmp_path, server)
    done = []
    r = katrain.upgrade(tmp_path, Pypi(server, "1.0.0"), install=lambda *a: done.append(a))
    assert r == "up to date" and not done


def test_failed_weekly_run_keeps_engine_and_raises_event(tmp_path, server, home, monkeypatch):
    first_install(tmp_path, server)
    before = state(tmp_path)
    monkeypatch.setattr(
        update.katrain,
        "upgrade",
        lambda *a, **k: (_ for _ in ()).throw(katrain.KaTrainError("planted")),
    )
    assert update.run(tmp_path, Pypi(server, "2.0.0")) == 1
    assert state(tmp_path) == before
    assert "planted" in (tmp_path / "logs" / "update-failed.txt").read_text()
    assert len(list((home / "events").glob("*-go-study-update.evt"))) == 1


def test_smoke_test_fails_when_katrain_exits_at_once():
    with pytest.raises(katrain.KaTrainError, match="exited with code 3"):
        katrain.smoke_test(cmd=[sys.executable, "-c", "import sys; sys.exit(3)"], seconds=10)


def test_smoke_test_passes_when_it_stays_up():
    katrain.smoke_test(cmd=[sys.executable, "-c", "import time; time.sleep(30)"], seconds=1)
