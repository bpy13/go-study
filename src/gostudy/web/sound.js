// A stone-click sound made in code (Web Audio): no sound file. Works in the page and in Node tests.
(function (root) {
  const KEY = "gostudy.sound";

  // Which sound a move from node `from` to node `to` makes: null (none), "stone" or "capture".
  // Only a step forward makes one (a jump forward once); back, sideways and a pass are silent.
  function soundFor(from, to) {
    if (!from || !to || from === to || !to.move || to.move[1] === "pass") return null;
    let n = to;
    while (n && n !== from) n = n.parent;
    if (!n) return null; // `from` is not an ancestor of `to`: back or another branch
    const before = to.parent && to.parent.stones ? to.parent.stones.size : 0;
    return to.stones && to.stones.size < before + 1 ? "capture" : "stone";
  }

  // `storage`: localStorage-like; `makeContext`: returns an AudioContext-like or throws/null.
  function createSound(storage, makeContext) {
    let ctx = null;
    let enabled = true;
    try { enabled = storage.getItem(KEY) !== "off"; } catch { /* storage off: stay on */ }

    function unlock() {
      if (ctx || !enabled) return;
      try { ctx = makeContext() || null; } catch { ctx = null; }
      if (ctx && ctx.state === "suspended" && ctx.resume) ctx.resume().catch(() => {});
    }

    function click(kind) {
      if (!enabled || !ctx || !kind) return false;
      try {
        const rate = ctx.sampleRate;
        const len = Math.floor(rate * (kind === "capture" ? 0.16 : 0.09));
        const buf = ctx.createBuffer(1, len, rate);
        const d = buf.getChannelData(0);
        const f = kind === "capture" ? 520 : 780; // a short woody tick plus a little noise
        for (let i = 0; i < len; i++) {
          const t = i / rate;
          const env = Math.exp(-t * (kind === "capture" ? 38 : 70));
          d[i] = env * (0.7 * Math.sin(2 * Math.PI * f * t) + 0.3 * (Math.random() * 2 - 1));
        }
        const src = ctx.createBufferSource();
        const gain = ctx.createGain();
        gain.gain.value = 0.5;
        src.buffer = buf;
        src.connect(gain);
        gain.connect(ctx.destination);
        src.start();
        return true;
      } catch {
        return false; // no sound: the page still works
      }
    }

    function setEnabled(on) {
      enabled = !!on;
      try { storage.setItem(KEY, enabled ? "on" : "off"); } catch { /* not remembered */ }
    }

    return { click, unlock, setEnabled, isEnabled: () => enabled };
  }

  const api = { createSound, soundFor, KEY };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.GoSound = api;
})(typeof self !== "undefined" ? self : this);
