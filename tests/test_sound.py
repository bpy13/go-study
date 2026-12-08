"""The phone page's stone sound (src/gostudy/web/sound.js), run under Node with a fake audio."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gostudy" / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

PRELUDE = """
const assert = require("assert");
const { createSound, soundFor } = require(SOUND_JS);
const store = () => { const m = new Map(); return {
  getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) }; };
function audio() {
  const log = { made: 0, started: 0 };
  const make = () => { log.made++; return {
    sampleRate: 8000, state: "running", destination: {},
    createBuffer: (c, n) => ({ getChannelData: () => new Float32Array(n) }),
    createGain: () => ({ gain: {}, connect() {} }),
    createBufferSource: () => ({ connect() {}, start() { log.started++; } }) }; };
  return { log, make };
}
const node = (parent, colour, point, size) => ({ parent, move: [colour, point], stones: { size } });
const root = { parent: null, move: null, stones: { size: 0 } };
const a = node(root, "B", "D4", 1), b = node(a, "W", "Q16", 2), c = node(b, "B", "D16", 3);
const cap = node(c, "W", "E4", 3); // one more stone played, one taken: 3 -> 3
""".replace("SOUND_JS", repr(str(WEB / "sound.js")))


def run(body):
    r = subprocess.run(
        [NODE, "-e", PRELUDE + body], capture_output=True, text=True, timeout=60, check=False
    )
    assert r.returncode == 0, r.stderr


def test_a_placed_move_makes_the_sound_and_a_step_back_does_not():
    run("""
    const { log, make } = audio();
    const s = createSound(store(), make);
    s.unlock();
    assert.strictEqual(soundFor(root, a), "stone");
    assert.strictEqual(s.click(soundFor(root, a)), true);
    assert.strictEqual(log.started, 1);
    assert.strictEqual(soundFor(a, root), null);      // back one
    assert.strictEqual(soundFor(c, root), null);      // back to the start
    assert.strictEqual(s.click(soundFor(b, a)), false);
    assert.strictEqual(log.started, 1);
    assert.strictEqual(soundFor(root, c), "stone");   // a jump forward: one sound
    assert.strictEqual(soundFor(c, cap), "capture");
    assert.strictEqual(soundFor(a, a), null);         // load / same node
    assert.strictEqual(soundFor(a, node(a, "W", "pass", 1)), null);
    const other = node(root, "W", "C3", 1);           // another branch
    assert.strictEqual(soundFor(a, other), null);
    """)


def test_no_sound_before_the_first_touch_or_when_switched_off():
    run("""
    const { log, make } = audio();
    const s = createSound(store(), make);
    assert.strictEqual(s.click("stone"), false);      // not unlocked yet
    s.unlock();
    assert.strictEqual(s.click("stone"), true);
    s.setEnabled(false);
    assert.strictEqual(s.click("stone"), false);
    assert.strictEqual(log.started, 1);
    """)


def test_the_switch_is_remembered_and_on_by_default():
    run("""
    const st = store();
    assert.strictEqual(createSound(st, audio().make).isEnabled(), true);
    createSound(st, audio().make).setEnabled(false);
    assert.strictEqual(createSound(st, audio().make).isEnabled(), false);
    createSound(st, audio().make).setEnabled(true);
    assert.strictEqual(createSound(st, audio().make).isEnabled(), true);
    """)


def test_the_page_works_without_audio_or_storage():
    run("""
    const broken = { getItem() { throw new Error("off"); }, setItem() { throw new Error("off"); } };
    const s = createSound(broken, () => { throw new Error("no audio"); });
    assert.strictEqual(s.isEnabled(), true);
    s.unlock();
    assert.strictEqual(s.click("stone"), false);
    s.setEnabled(false);
    const none = createSound(store(), () => null);
    none.unlock();
    assert.strictEqual(none.click("capture"), false);
    """)


def test_the_page_loads_the_sound_script_and_has_the_switch():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.index("/sound.js") < page.index("/app.js")
    assert 'id="sound-switch"' in page
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "soundFor(state.cur, node)" in app
