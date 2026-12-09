"""Engine processes start without a console window of their own."""

import subprocess
import sys

import pytest

from gostudy import katago


@pytest.mark.skipif(sys.platform != "win32", reason="console windows are a Windows matter")
def test_engine_starts_with_no_console_window(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(katago, "POLITE", True)

    class FakePopen:
        pid = 0

        def __init__(self, cmd, **kw):
            seen.update(kw)

    monkeypatch.setattr(katago.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(katago, "_keep_off_reserved_cpus", lambda pid: None)
    katago._spawn(["katago.exe", "analysis"], tmp_path)
    assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert seen["creationflags"] & subprocess.BELOW_NORMAL_PRIORITY_CLASS
