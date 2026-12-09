"""Keep every test away from the real KaTrain settings and the real orchestrator events."""

import pytest

from gostudy import katago, katrain


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(katrain, "user_config_path", lambda h=None: home / "katrain-config.json")
    monkeypatch.setattr(katrain, "package_config_path", lambda: home / "package-config.json")
    (home / "package-config.json").write_text('{"engine": {}, "general": {}}')
    monkeypatch.setenv("ORCHESTRATOR_EVENTS", str(home / "events"))
    monkeypatch.setattr(katrain, "installed_version", lambda: "1.0.0")
    return home


@pytest.fixture(autouse=True)
def fake_engine_at_normal_priority(monkeypatch):
    """The real engine yields to other work (below normal priority, off the reserved CPUs). A
    fake engine doing the same starves when the PC is busy and makes the tests time-dependent."""
    monkeypatch.setattr(katago, "POLITE", False)
