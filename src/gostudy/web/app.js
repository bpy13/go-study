// The phone page: one analysis board, as on KaTrain's analysis screen.
// Tap to play (both colours in turn), step back and forward, variations kept; the engine
// switch shows the PC engine's best moves with win chance and score on the board; "Save .sgf"
// saves the board, with every variation, into games/ on the PC under a name the owner types.
// Plain JS, no build step. Talks only to this server's /api, with the access token in a header.
"use strict";

const COLUMNS = "ABCDEFGHJKLMNOPQRST";
const SVG = "http://www.w3.org/2000/svg";
const TOKEN_KEY = "gostudy.token";
const ENGINE_KEY = "gostudy.engine";
const BOARD_KEY = "gostudy.board";
const PAD = 0.3; // extra board margin (in cells) on the left and bottom for the coordinates
const FETCH_MS = 20000;
const ANALYSE_MS = 330000; // the server waits up to 300 s for one position
const LOW_VISITS = 25; // KaTrain's default: fewer visits than this and a move is only a dot
const ASK_DELAY_MS = 180; // stepping quickly through moves asks only for the one stopped at
const QUICK_VISITS = 40; // a quick first look, then the full one (the server's try_visits)
const RULES_SGF = {
  japanese: "Japanese", chinese: "Chinese", korean: "Korean", aga: "AGA",
  "new-zealand": "NZ", "tromp-taylor": "Tromp-Taylor",
};
const $ = (id) => document.getElementById(id);

const state = {
  token: localStorage.getItem(TOKEN_KEY) || "",
  engineOn: localStorage.getItem(ENGINE_KEY) !== "off",
  board: null, // {size, komi, rules, setup: {B, W}, first, name}
  root: null, // tree of moves: {move: [colour, point] | null, parent, children, next, stones, num}
  cur: null,
  asking: null, // {node, controller} while a position is with the engine
  askTimer: 0,
  engineError: "",
};

// ---------- sound ----------
// Audio starts on the first touch (phones refuse it before); without Web Audio the page is silent.
const sound = GoSound.createSound(localStorage, () => {
  const AC = window.AudioContext || window.webkitAudioContext;
  return AC ? new AC() : null;
});
document.addEventListener("pointerdown", () => sound.unlock());
document.addEventListener("keydown", () => sound.unlock());

// ---------- API ----------
class AuthError extends Error {}

async function api(path, options = {}, ms = FETCH_MS) {
  if (!state.token) throw new AuthError("");
  const headers = { "X-Token": state.token, ...(options.headers || {}) };
  const signal = options.signal && AbortSignal.any
    ? AbortSignal.any([options.signal, AbortSignal.timeout(ms)])
    : options.signal || AbortSignal.timeout(ms);
  let resp;
  try {
    resp = await fetch(path, { ...options, headers, signal });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    if (e.name === "TimeoutError") throw new Error("The PC did not answer in time.");
    throw new Error("Cannot reach the PC. Is the review server running, and is this phone on its network?");
  }
  if (resp.status === 401) throw new AuthError("The access token was not accepted.");
  if (resp.status === 409) { // a newer position took this one's place on the engine
    const e = new Error("replaced");
    e.name = "AbortError";
    throw e;
  }
  let body = null;
  try { body = await resp.json(); } catch { /* not JSON */ }
  if (!resp.ok) {
    throw new Error((body && body.detail && String(body.detail)) || `The PC answered ${resp.status}.`);
  }
  return body;
}

// The token is asked for only when the engine or the PC's files are first needed.
let afterToken = null;
function askToken(message, then) {
  afterToken = then || null;
  const err = $("token-error");
  err.textContent = message || "";
  err.hidden = !message;
  $("token-input").value = "";
  if (!$("token-dialog").open) $("token-dialog").showModal();
  $("token-input").focus();
}

function handleAuth(e, then) {
  if (!(e instanceof AuthError)) return false;
  if (e.message) {
    localStorage.removeItem(TOKEN_KEY);
    state.token = "";
  }
  askToken(e.message, then);
  return true;
}

$("token-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const input = $("token-input");
  const value = input.value.trim();
  const err = $("token-error");
  if (value.length < 20) {
    err.textContent = "That is too short for the token: copy the whole value of \"token\".";
    err.hidden = false;
    input.focus();
    return;
  }
  state.token = value;
  try {
    await api("/api/status");
  } catch (e) {
    state.token = "";
    err.textContent = e.message;
    err.hidden = false;
    input.focus();
    return;
  }
  localStorage.setItem(TOKEN_KEY, value);
  $("token-dialog").close();
  const then = afterToken;
  afterToken = null;
  if (then) then();
});

$("token-dialog").addEventListener("close", () => {
  if (!state.token && state.engineOn) setEngine(false); // no token: a plain board
  afterToken = null;
});

// ---------- Go rules ----------
function parsePoint(p, size) {
  if (!p || p === "pass") return null;
  const col = COLUMNS.indexOf(p[0]);
  const row = Number(p.slice(1)) - 1;
  if (col < 0 || col >= size || !(row >= 0 && row < size)) return null;
  return { col, row };
}

function pointName(col, row) { return `${COLUMNS[col]}${row + 1}`; }

function neighbours(p, size) {
  const { col, row } = parsePoint(p, size);
  const out = [];
  if (col > 0) out.push(pointName(col - 1, row));
  if (col < size - 1) out.push(pointName(col + 1, row));
  if (row > 0) out.push(pointName(col, row - 1));
  if (row < size - 1) out.push(pointName(col, row + 1));
  return out;
}

function group(stones, p, size) {
  const colour = stones.get(p);
  const seen = new Set([p]);
  const todo = [p];
  let liberties = 0;
  while (todo.length) {
    for (const n of neighbours(todo.pop(), size)) {
      const c = stones.get(n);
      if (!c) liberties++;
      else if (c === colour && !seen.has(n)) { seen.add(n); todo.push(n); }
    }
  }
  return { stones: seen, liberties };
}

// The stones after `colour` plays at p; null if the point is taken, off the board, or the
// move would take its own last liberty (`strict`; a record may hold such a move).
function play(stones, colour, p, size, strict = true) {
  const next = new Map(stones);
  if (p === "pass") return next;
  if (!parsePoint(p, size) || next.has(p)) return null;
  next.set(p, colour);
  for (const n of neighbours(p, size)) {
    if (next.get(n) && next.get(n) !== colour) {
      const g = group(next, n, size);
      if (!g.liberties) for (const s of g.stones) next.delete(s);
    }
  }
  const own = group(next, p, size);
  if (!own.liberties) {
    if (strict) return null;
    for (const s of own.stones) next.delete(s);
  }
  return next;
}

function sameStones(a, b) {
  if (a.size !== b.size) return false;
  for (const [p, c] of a) if (b.get(p) !== c) return false;
  return true;
}

const other = (c) => (c === "B" ? "W" : "B");
const toPlay = (node) => (node.move ? other(node.move[0]) : state.board.first);

// ---------- the move tree ----------
function setupStones(board) {
  const stones = new Map();
  for (const c of ["B", "W"]) for (const p of board.setup[c] || []) stones.set(p, c);
  return stones;
}

function newTree(board) {
  state.board = board;
  state.root = { move: null, parent: null, children: [], next: 0, stones: setupStones(board), num: 0 };
  state.cur = state.root;
  state.engineError = "";
  $("title").textContent = board.name || "Analysis";
  document.title = `${board.name || "Analysis"} – Go review`;
}

function child(node, colour, point, stones) {
  const c = { move: [colour, point], parent: node, children: [], next: 0, stones, num: node.num + 1 };
  node.children.push(c);
  node.next = node.children.length - 1;
  return c;
}

// Play at p (or pass) for the side to move: an existing branch is followed, else a new one starts.
function playAt(p) {
  const node = state.cur;
  const colour = toPlay(node);
  const i = node.children.findIndex((c) => c.move[0] === colour && c.move[1] === p);
  if (i >= 0) {
    node.next = i;
    goTo(node.children[i]);
    return;
  }
  const stones = play(node.stones, colour, p, state.board.size);
  if (!stones) return flash(p === "pass" ? "" : `${p} cannot be played.`);
  if (p !== "pass" && node.parent && sameStones(stones, node.parent.stones)) {
    return flash(`${p} retakes a ko at once: play elsewhere first.`);
  }
  goTo(child(node, colour, p, stones));
  saveLocal();
}

function goTo(node) {
  if (!node) return;
  sound.click(GoSound.soundFor(state.cur, node));
  if (node.parent) node.parent.next = node.parent.children.indexOf(node);
  state.cur = node;
  state.engineError = "";
  render();
}

function lineEnd(node) {
  while (node.children.length) node = node.children[node.next];
  return node;
}

function movesTo(node) {
  const out = [];
  for (let n = node; n.move; n = n.parent) out.push(n.move);
  return out.reverse();
}

let flashTimer = 0;
function flash(text) {
  if (!text) return;
  $("move-info").textContent = text;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(renderMoveInfo, 2500);
}

// ---------- keep the board on the phone between visits ----------
function encode(node) {
  return node.children.length
    ? { m: node.move, n: node.next, c: node.children.map(encode) }
    : { m: node.move };
}

let saveTimer = 0;
function saveLocal() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try {
      localStorage.setItem(BOARD_KEY, JSON.stringify({
        board: state.board, tree: encode(state.root), at: movesTo(state.cur),
      }));
    } catch { /* storage full or off: the board still works */ }
  }, 300);
}

function restoreLocal() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem(BOARD_KEY) || "null"); } catch { saved = null; }
  if (!saved || !saved.board || !saved.tree) return false;
  try {
    newTree(saved.board);
    const build = (node, data) => {
      for (const d of data.c || []) {
        const [colour, p] = d.m;
        const stones = play(node.stones, colour, p, state.board.size, false) || node.stones;
        build(child(node, colour, p, stones), d);
      }
      node.next = Math.min(data.n || 0, Math.max(0, node.children.length - 1));
    };
    build(state.root, saved.tree);
    let node = state.root;
    for (const [colour, p] of saved.at || []) {
      const c = node.children.find((k) => k.move[0] === colour && k.move[1] === p);
      if (!c) break;
      node = c;
    }
    state.cur = node;
    return true;
  } catch {
    return false;
  }
}

// ---------- the engine ----------
function setEngine(on) {
  state.engineOn = on;
  $("engine-switch").checked = on;
  localStorage.setItem(ENGINE_KEY, on ? "on" : "off");
  if (!on) stopAsking();
  state.engineError = "";
  render();
}

$("engine-switch").addEventListener("change", (e) => setEngine(e.target.checked));

function stopAsking() {
  clearTimeout(state.askTimer);
  state.askTimer = 0;
  if (state.asking) state.asking.controller.abort();
  state.asking = null;
}

// Ask for the shown position unless it is known or already asked for.
function scheduleAsk() {
  if (!state.engineOn) return;
  const node = state.cur;
  if ((node.analysis && !node.analysis.quick) || (state.asking && state.asking.node === node)) return;
  if (state.engineError) return; // waits for "Try again"
  if (!state.token && $("token-dialog").open) return;
  stopAsking();
  state.askTimer = setTimeout(() => ask(node), ASK_DELAY_MS);
}

async function ask(node) {
  if (!state.token) {
    askToken("", () => { state.engineError = ""; render(); });
    return;
  }
  const quick = !node.analysis;
  const controller = new AbortController();
  state.asking = { node, controller };
  renderEngineStatus();
  const b = state.board;
  try {
    const res = await api("/api/position", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        size: b.size, komi: b.komi, rules: b.rules, first: b.first,
        black: b.setup.B || [], white: b.setup.W || [],
        moves: movesTo(node).map(([color, point]) => ({ color, point })),
        visits: quick ? QUICK_VISITS : undefined,
      }),
      signal: controller.signal,
    }, ANALYSE_MS);
    node.analysis = { ...res, quick };
  } catch (e) {
    if (e.name === "AbortError") return;
    if (state.asking && state.asking.node === node) state.asking = null;
    if (handleAuth(e, () => { state.engineError = ""; render(); })) return;
    state.engineError = e.message;
  }
  if (state.asking && state.asking.node === node) state.asking = null;
  render();
}

// ---------- drawing ----------
function el(tag, attrs = {}, ...kids) {
  const ns = ["svg", "rect", "line", "circle", "text", "tspan", "g"].includes(tag);
  const e = ns ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  for (const k of kids) e.append(k);
  return e;
}

const pct = (wr) => `${Math.round(wr * 100)}%`;
const signed = (x) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(1)}`;
const fmtLead = (lead) => `${lead >= 0 ? "B" : "W"}+${Math.abs(lead).toFixed(1)}`;

function render() {
  if (!state.board) return;
  const node = state.cur;
  const a = state.engineOn ? node.analysis : null;
  $("first").disabled = $("prev").disabled = !node.parent;
  $("next").disabled = $("last").disabled = !node.children.length;
  drawBoard(node, a);
  drawWinbar(a);
  renderMoveInfo();
  renderEngineStatus();
  scheduleAsk();
}

function renderMoveInfo() {
  const node = state.cur;
  const mover = toPlay(node);
  const siblings = node.parent ? node.parent.children.length : 1;
  const where = siblings > 1 ? ` · branch ${node.parent.children.indexOf(node) + 1} of ${siblings}` : "";
  const ahead = lineEnd(node).num - node.num;
  const last = node.move ? `Move ${node.num}: ${node.move[0]} ${node.move[1] === "pass" ? "passes" : node.move[1]}` : "Start";
  $("move-info").textContent = `${last}${where} · ${mover} to play${ahead ? ` · ${ahead} more` : ""}`;
}

function renderEngineStatus() {
  const s = $("engine-status");
  const info = $("eval-info");
  s.replaceChildren();
  if (!state.engineOn) {
    info.textContent = "Engine off";
    s.textContent = "Tap the board to place stones. Turn the engine on for its best moves.";
    return;
  }
  const a = state.cur.analysis;
  if (a) {
    const mover = a.toPlay;
    const top = a.best[0];
    info.textContent = `${fmtLead(a.scoreLead)} · Black ${pct(a.winrate)}`;
    s.textContent = top
      ? `Best for ${mover}: ${top.move} (win ${pct(mover === "B" ? top.winrate : 1 - top.winrate)}, ` +
        `score ${signed(mover === "B" ? top.scoreLead : -top.scoreLead)}) · ${a.visits} visits`
      : `${a.visits} visits`;
    if (a.quick) s.textContent += " · a closer look is coming";
    return;
  }
  if (state.engineError) {
    info.textContent = "Engine stopped";
    const retry = el("button", { class: "link", type: "button" }, "Try again");
    retry.addEventListener("click", () => { state.engineError = ""; render(); });
    s.append(el("span", { class: "error" }, state.engineError), " ", retry);
    return;
  }
  info.textContent = "Thinking…";
  s.textContent = "The engine on the PC is looking at this position.";
}

function drawWinbar(a) {
  const svg = $("winbar");
  const parts = [el("rect", { class: "bar-w", x: 0, y: 0, width: 100, height: 10 })];
  if (a) parts.push(el("rect", { class: "bar-b", x: 0, y: 0, width: (a.winrate * 100).toFixed(2), height: 10 }));
  parts.push(el("line", { class: "bar-mid", x1: 50, y1: 0, x2: 50, y2: 10 }));
  svg.replaceChildren(...parts);
  svg.classList.toggle("idle", !a);
}

function quality(loss, i) {
  if (i === 0) return "q-top";
  if (loss < 1) return "q-ok";
  if (loss < 3) return "q-mid";
  return "q-bad";
}

function drawBoard(node, a) {
  const n = state.board.size;
  const stones = node.stones;
  const svg = $("board");
  const span = n + 1 + PAD; // a cell of margin on each side, a little more for the labels
  svg.setAttribute("viewBox", `${-PAD} 0 ${span} ${span}`);
  const xy = (p) => {
    const q = parsePoint(p, n);
    return q && [1 + q.col, n - q.row];
  };
  const parts = [el("rect", { class: "wood", x: -PAD, y: 0, width: span, height: span })];
  const w = 0.05;
  for (let i = 0; i < n; i++) {
    parts.push(el("line", { class: "grid", x1: 1, y1: 1 + i, x2: n, y2: 1 + i, "stroke-width": w }));
    parts.push(el("line", { class: "grid", x1: 1 + i, y1: 1, x2: 1 + i, y2: n, "stroke-width": w }));
    parts.push(el("text", { class: "coord", x: 1 + i, y: n + 0.9, "font-size": 0.4, "text-anchor": "middle" }, COLUMNS[i]));
    parts.push(el("text", { class: "coord", x: 0.27, y: n - i + 0.14, "font-size": 0.4, "text-anchor": "middle" }, String(i + 1)));
  }
  for (const [c, r] of stars(n)) parts.push(el("circle", { class: "star", cx: 1 + c, cy: n - r, r: 0.12 }));
  for (const [p, c] of stones) {
    const at = xy(p);
    if (at) parts.push(el("circle", { class: c === "B" ? "b" : "w", cx: at[0], cy: at[1], r: 0.47, "stroke-width": 0.04 }));
  }
  const last = node.move && xy(node.move[1]);
  if (last) parts.push(el("circle", { class: "last", cx: last[0], cy: last[1], r: 0.22, "stroke-width": 0.09 }));
  if (a && a.best.length) {
    const sign = a.toPlay === "B" ? 1 : -1;
    const topLead = a.best[0].scoreLead * sign;
    // every move the engine returned is drawn, as KaTrain does. A move with very few visits
    // (KaTrain: under 25) is a small faint dot with no numbers; a weaker move is smaller.
    const low = Math.min(LOW_VISITS, Math.max(1, Math.round(a.best[0].visits * 0.1)));
    a.best.forEach((b, i) => {
      const at = xy(b.move);
      if (!at || stones.has(b.move)) return;
      const lead = b.scoreLead * sign;
      const wr = a.toPlay === "B" ? b.winrate : 1 - b.winrate;
      const loss = topLead - lead;
      const few = i > 0 && b.visits < low;
      const r = few ? 0.2 : i === 0 || loss < 1 ? 0.48 : loss < 3 ? 0.42 : 0.36;
      const kids = [el("circle", { cx: at[0], cy: at[1], r })];
      if (!few) {
        kids.push(el("text", { class: "best-win", x: at[0], y: at[1] - 0.12, "font-size": r < 0.4 ? 0.3 : 0.36 }, String(Math.round(wr * 100))));
        kids.push(el("text", { class: "best-score", x: at[0], y: at[1] + 0.24, "font-size": r < 0.4 ? 0.22 : 0.27 }, signed(lead)));
      }
      parts.push(el("g", { class: `best ${quality(loss, i)}${few ? " few" : ""}` }, ...kids));
    });
  }
  const nxt = node.children.length && node.children[node.next].move;
  const nextAt = nxt && xy(nxt[1]);
  if (nextAt && !(a && a.best.some((b) => b.move === nxt[1]))) {
    parts.push(el("circle", { class: `next next-${nxt[0]}`, cx: nextAt[0], cy: nextAt[1], r: 0.42, "stroke-width": 0.07 }));
  }
  svg.replaceChildren(...parts);
  const shown = a ? `; engine's first choice ${a.best[0] ? a.best[0].move : "none"}` : "";
  svg.setAttribute("aria-label", `Go board, ${n} by ${n}, ${stones.size} stones, ${toPlay(node)} to play${shown}`);
}

function stars(n) {
  if (n < 7) return [];
  const e = n >= 13 ? 3 : 2;
  const m = (n - 1) / 2;
  const pts = [[e, e], [e, n - 1 - e], [n - 1 - e, e], [n - 1 - e, n - 1 - e]];
  if (n % 2 === 1) pts.push([m, m]);
  if (n >= 19) pts.push([m, e], [m, n - 1 - e], [e, m], [n - 1 - e, m]);
  return pts;
}

// ---------- controls ----------
$("first").addEventListener("click", () => goTo(state.root));
$("prev").addEventListener("click", () => goTo(state.cur.parent));
$("next").addEventListener("click", () => goTo(state.cur.children[state.cur.next]));
$("last").addEventListener("click", () => goTo(lineEnd(state.cur)));
$("pass").addEventListener("click", () => playAt("pass"));
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]") || e.target.matches("input, textarea")) return;
  if (e.key === "ArrowLeft") goTo(state.cur.parent);
  else if (e.key === "ArrowRight") goTo(state.cur.children[state.cur.next]);
});

function boardPoint(ev) {
  const n = state.board.size;
  const r = $("board").getBoundingClientRect();
  const cell = r.width / (n + 1 + PAD);
  const col = Math.round((ev.clientX - r.left) / cell - PAD) - 1;
  const row = n - Math.round((ev.clientY - r.top) / cell);
  if (col < 0 || col >= n || row < 0 || row >= n) return null;
  return pointName(col, row);
}

let press = null;
$("board").addEventListener("pointerdown", (ev) => { press = { x: ev.clientX, y: ev.clientY, id: ev.pointerId }; });
$("board").addEventListener("pointercancel", () => { press = null; });
$("board").addEventListener("pointerup", (ev) => {
  if (!press || press.id !== ev.pointerId) return;
  const moved = Math.hypot(ev.clientX - press.x, ev.clientY - press.y);
  press = null;
  if (moved > 12) return; // a scroll, not a tap
  const p = boardPoint(ev);
  if (p) playAt(p);
});

// ---------- SGF out ----------
function sgfPoint(p, size) {
  const q = parsePoint(p, size);
  if (!q) return ""; // a pass
  return String.fromCharCode(97 + q.col) + String.fromCharCode(97 + (size - 1 - q.row));
}

const sgfText = (s) => String(s).replace(/\\/g, "\\\\").replace(/]/g, "\\]");

function toSgf() {
  const b = state.board;
  const d = new Date();
  const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  let head = `;GM[1]FF[4]CA[UTF-8]AP[go-study]SZ[${b.size}]KM[${b.komi}]RU[${RULES_SGF[b.rules] || "Japanese"}]DT[${date}]`;
  if (b.name) head += `GN[${sgfText(b.name)}]`;
  for (const [c, prop] of [["B", "AB"], ["W", "AW"]]) {
    const pts = b.setup[c] || [];
    if (pts.length) head += prop + pts.map((p) => `[${sgfPoint(p, b.size)}]`).join("");
  }
  if (!state.root.children.length || b.first !== "B") head += `PL[${b.first}]`;
  const out = [head];
  // a loop along each line, a new call only where it branches
  const walk = (start) => {
    let node = start;
    let text = "";
    for (;;) {
      text += `;${node.move[0]}[${sgfPoint(node.move[1], b.size)}]`;
      if (node.children.length === 1) { node = node.children[0]; continue; }
      for (const c of node.children) text += `(${walk(c)})`;
      return text;
    }
  };
  const kids = state.root.children;
  if (kids.length === 1) out.push(walk(kids[0]));
  else for (const c of kids) out.push(`(${walk(c)})`);
  return `(${out.join("")})\n`;
}

function defaultName() {
  const d = new Date();
  const two = (x) => String(x).padStart(2, "0");
  const stamp = `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}${two(d.getMinutes())}`;
  const base = (state.board.name || "go-study").replace(/\.sgf$/i, "").replace(/[^\p{L}\p{N} ._-]+/gu, "_")
    .replace(/^[ ._-]+|[ ._-]+$/g, "").slice(0, 60) || "go-study";
  return `${base} ${stamp}.sgf`;
}

// The typed name, checked: {name} ending in .sgf, or {error}. The server would replace any
// other character with "_" and strip the ends; refusing them here keeps the saved name as typed.
const RESERVED = /^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/i;
function checkName(raw) {
  let base = String(raw).trim();
  if (/\.sgf$/i.test(base)) base = base.slice(0, -4).trimEnd();
  if (!base) return { error: "Type a name for the file." };
  const bad = [...new Set(base.match(/[^\p{L}\p{N} ._-]/gu) || [])];
  if (bad.length) {
    return { error: `A file name cannot hold ${bad.map((c) => `“${c}”`).join(" ")}: use letters, digits, spaces, dots, dashes and underscores.` };
  }
  if (/^[ ._-]|[ ._-]$/.test(base)) return { error: "Start and end the name with a letter or a digit." };
  if (base.length > 80) return { error: `That name is ${base.length} characters: keep it to 80.` };
  if (RESERVED.test(base)) return { error: `Windows keeps “${base}” for itself: choose another name.` };
  return { name: `${base}.sgf` };
}

function saveError(text) {
  const err = $("save-error");
  err.textContent = text || "";
  err.hidden = !text;
  if (text) $("save-name").focus();
}

$("save-sgf").addEventListener("click", () => {
  const setup = state.board.setup;
  if (!state.root.children.length && !(setup.B || []).length && !(setup.W || []).length) {
    flash("Place some stones first: an empty board is not saved.");
    return;
  }
  $("save-name").value = defaultName();
  saveError("");
  // Chrome on Android refuses a download from a page that is not https ("File can't be
  // downloaded securely"), so the phone download is offered only where the browser allows it.
  $("save-download").hidden = !window.isSecureContext;
  $("save-dialog").showModal();
  const input = $("save-name");
  input.focus();
  input.setSelectionRange(0, input.value.length - 4); // the name, not ".sgf"
});

async function saveOnPc() {
  const { name, error } = checkName($("save-name").value);
  if (error) return saveError(error);
  saveError("");
  $("save-name").value = name;
  const button = $("save-submit");
  button.disabled = true;
  button.textContent = "Saving…";
  try {
    const res = await api(`/api/games?name=${encodeURIComponent(name)}`, {
      method: "POST", body: new TextEncoder().encode(toSgf()),
      headers: { "Content-Type": "application/x-go-sgf" },
    });
    const where = `the games folder on the PC: games\\${res.id}`;
    $("save-status").textContent = res.already
      ? `This board is already saved, unchanged, in ${where}.`
      : res.id === name
        ? `Saved in ${where}.`
        : `${name} was already taken, so it is saved in ${where}.`;
    $("save-dialog").close();
  } catch (e) {
    if (handleAuth(e, saveOnPc)) return;
    saveError(`Not saved: ${e.message}`);
  } finally {
    button.disabled = false;
    button.textContent = "Save on the PC";
  }
}

$("save-form").addEventListener("submit", (ev) => { ev.preventDefault(); saveOnPc(); });

$("save-download").addEventListener("click", () => {
  const { name, error } = checkName($("save-name").value);
  if (error) return saveError(error);
  const url = URL.createObjectURL(new Blob([toSgf()], { type: "application/x-go-sgf" }));
  const a = el("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  $("save-status").textContent = `Downloaded ${name} to this device.`;
  $("save-dialog").close();
});

// ---------- the menu: a new board ----------
$("menu-open").addEventListener("click", () => {
  $("new-komi").value = String(state.board.komi);
  for (const r of document.querySelectorAll('input[name="size"]')) r.checked = Number(r.value) === state.board.size;
  $("menu").showModal();
});

for (const b of document.querySelectorAll("[data-close]")) {
  b.addEventListener("click", () => b.closest("dialog").close());
}
for (const d of document.querySelectorAll("dialog")) {
  // a tap on the backdrop closes it (browsers without closedby="any")
  d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
}

$("new-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const komi = Number($("new-komi").value);
  const err = $("new-error");
  if (!Number.isFinite(komi) || komi < -150 || komi > 150 || Math.round(komi * 2) !== komi * 2) {
    err.textContent = "Komi is a number in half points, like 6.5 or 7.";
    err.hidden = false;
    $("new-komi").focus();
    return;
  }
  err.hidden = true;
  const size = Number(new FormData(ev.target).get("size"));
  stopAsking();
  newTree({ size, komi, rules: "japanese", setup: { B: [], W: [] }, first: "B", name: "" });
  saveLocal();
  $("menu").close();
  render();
});

// ---------- start ----------
$("sound-switch").checked = sound.isEnabled();
$("sound-switch").addEventListener("change", (e) => { sound.setEnabled(e.target.checked); sound.unlock(); });
$("engine-switch").checked = state.engineOn;
if (!restoreLocal()) newTree({ size: 19, komi: 6.5, rules: "japanese", setup: { B: [], W: [] }, first: "B", name: "" });
render();
