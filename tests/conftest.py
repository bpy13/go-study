"""Keep every test away from the real KaTrain settings and the real orchestrator events."""

import pytest

from gostudy import katrain


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(katrain, "user_config_path", lambda h=None: home / "katrain-config.json")
    monkeypatch.setattr(katrain, "package_config_path", lambda: home / "package-config.json")
    (home / "package-config.json").write_text('{"engine": {}, "general": {}}')
    monkeypatch.setenv("ORCHESTRATOR_EVENTS", str(home / "events"))
    monkeypatch.setattr(katrain, "installed_version", lambda: "1.0.0")
    return home
