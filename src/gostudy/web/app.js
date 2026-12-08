// The phone review page: token once, game list, board with review, try-a-move.
// Plain JS, no build step. Talks only to this server's /api (token in a header).
"use strict";

const COLUMNS = "ABCDEFGHJKLMNOPQRST";
const SVG = "http://www.w3.org/2000/svg";
const TOKEN_KEY = "gostudy.token";
const POLL_MS = 1500;
const PAD = 0.3; // extra board margin (in cells) on the left and bottom for the coordinates
const FETCH_MS = 20000;
const TRY_MS = 330000; // the server waits up to 300 s for a tried move
const $ = (id) => document.getElementById(id);

const state = {
  token: localStorage.getItem(TOKEN_KEY) || "",
  games: null, // list from /api/games
  skipped: [],
  game: null, // /api/game detail
  positions: [], // board after each turn: Map point -> "B"/"W"
  review: null, // {status, turns: {turn: summary}, mistakes, done, total}
  turn: 0,
  showBest: true,
  trying: false,
  tried: [], // [{color, point}]
  tryResult: null,
  tryPending: false,
  gen: 0, // bumps when the game view changes; stale answers are dropped
  pollTimer: 0,
};

// ---------- API ----------
class AuthError extends Error {}

async function api(path, options = {}, ms = FETCH_MS) {
  const headers = { "X-Token": state.token, ...(options.headers || {}) };
  let resp;
  try {
    resp = await fetch(path, { ...options, headers, signal: AbortSignal.timeout(ms) });
  } catch (e) {
    if (e.name === "TimeoutError") throw new Error("The PC did not answer in time.");
    throw new Error("Cannot reach the PC. Is the review server running, and is this phone on its network?");
  }
  if (resp.status === 401) throw new AuthError("The access token was not accepted.");
  let body = null;
  try { body = await resp.json(); } catch { /* not JSON */ }
  if (!resp.ok && !(body && body.status === "error")) {
    throw new Error((body && body.detail && String(body.detail)) || `The PC answered ${resp.status}.`);
  }
  return body;
}

function handleAuth(e) {
  if (!(e instanceof AuthError)) return false;
  localStorage.removeItem(TOKEN_KEY);
  state.token = "";
  showToken(e.message);
  return true;
}

// ---------- views and routing ----------
function show(id) {
  for (const v of document.querySelectorAll(".view")) v.hidden = v.id !== id;
}

function route() {
  stopPolling();
  if (!state.token) return showToken("");
  const m = location.hash.match(/^#\/g\/([^/]+)(?:\/(\d+))?$/);
  if (m) return openGame(decodeURIComponent(m[1]), m[2] ? Number(m[2]) : null);
  showList();
}

function showToken(message) {
  show("view-token");
  const err = $("token-error");
  err.textContent = message;
  err.hidden = !message;
  $("token-input").value = "";
  $("token-input").focus();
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
  err.hidden = true;
  route();
});

$("forget-token").addEventListener("click", () => {
  localStorage.removeItem(TOKEN_KEY);
  state.token = "";
  location.hash = "";
  showToken("");
});

window.addEventListener("hashchange", route);

// ---------- game list ----------
async function showList(reload = false) {
  show("view-list");
  document.title = "Go review";
  if (state.games && !reload) return renderList();
  const list = $("games");
  list.replaceChildren(...[0, 1, 2].map(() => el("li", { class: "skeleton", "aria-hidden": "true" })));
  $("list-status").textContent = "Loading your games…";
  try {
    const data = await api("/api/games");
    state.games = data.games;
    state.skipped = data.skipped || [];
  } catch (e) {
    if (handleAuth(e)) return;
    list.replaceChildren();
    $("list-status").textContent = "";
    const retry = el("button", { class: "primary", type: "button" }, "Try again");
    retry.addEventListener("click", () => showList(true));
    list.append(el("li", { class: "empty" }, el("p", { class: "error" }, e.message), retry));
    return;
  }
  renderList();
}

function renderList() {
  const q = $("search").value.trim().toLowerCase();
  const games = state.games || [];
  const shown = games.filter((g) =>
    !q || [g.name, g.black, g.white, g.date, g.result, g.id].join(" ").toLowerCase().includes(q));
  const list = $("games");
  list.replaceChildren();
  $("search").hidden = !games.length;
  if (!games.length) {
    $("list-status").textContent = "";
    list.append(el("li", { class: "empty card" },
      el("p", {}, "No game records yet."),
      el("p", { class: "muted small" },
        "Put .sgf files in the games folder on the PC (KaTrain saves there), then reload.")));
  } else {
    $("list-status").textContent = q
      ? `${shown.length} of ${games.length} games match.`
      : `${games.length} game${games.length === 1 ? "" : "s"}.`;
  }
  for (const g of shown) {
    const b = el("button", { class: "game", type: "button" },
      el("span", { class: "game-name" }, g.name || g.id),
      el("span", { class: "game-date" }, g.date || ""),
      el("span", { class: "game-meta" }, gameMeta(g)));
    b.addEventListener("click", () => { location.hash = `#/g/${encodeURIComponent(g.id)}`; });
    list.append(el("li", {}, b));
  }
  const sk = $("skipped");
  sk.hidden = !state.skipped.length;
  if (state.skipped.length) {
    sk.querySelector("summary").textContent =
      `${state.skipped.length} file${state.skipped.length === 1 ? "" : "s"} could not be read`;
    $("skipped-list").replaceChildren(...state.skipped.map((s) => el("li", {}, `${s.id}: ${s.reason}`)));
  }
}

function gameMeta(g) {
  const players = g.black || g.white ? `${g.black || "?"} (B) – ${g.white || "?"} (W)` : "";
  const bits = [players, g.result, `${g.moves} moves`, `${g.size}×${g.size}`];
  if (g.handicap) bits.push(`H${g.handicap}`);
  return bits.filter(Boolean).join(" · ");
}

$("search").addEventListener("input", renderList);
$("list-reload").addEventListener("click", () => showList(true));

// ---------- one game ----------
async function openGame(id, turn) {
  show("view-game");
  const gen = ++state.gen;
  const same = state.game && state.game.id === id;
  resetTry();
  if (!same) {
    state.game = null;
    state.review = null;
    $("game-title").textContent = "Loading…";
    $("progress").hidden = true;
    $("review-error").hidden = true;
    $("board").replaceChildren();
    $("mistakes").replaceChildren();
    $("best-list").replaceChildren();
    $("graph").replaceChildren();
    $("move-info").textContent = "";
    $("eval-info").textContent = "";
    try {
      const g = await api(`/api/game?id=${encodeURIComponent(id)}`);
      if (gen !== state.gen) return;
      state.game = g;
      state.positions = replay(g);
    } catch (e) {
      if (gen !== state.gen || handleAuth(e)) return;
      $("game-title").textContent = "Game not found";
      showReviewError(e.message, () => openGame(id, turn));
      return;
    }
  }
  const g = state.game;
  $("game-title").textContent = g.name || g.id;
  document.title = `${g.name || "Game"} – Go review`;
  $("slider").max = String(g.move_list.length);
  setTurn(turn ?? (same ? state.turn : 0));
  if (!state.review || state.review.status !== "done") loadReview(gen);
}

function showReviewError(message, retry) {
  const p = $("review-error");
  p.textContent = message + " ";
  if (retry) {
    const b = el("button", { class: "link", type: "button" }, "Try again");
    b.addEventListener("click", retry);
    p.append(b);
  }
  p.hidden = false;
}

async function loadReview(gen, retry = false) {
  stopPolling();
  const g = state.game;
  let data;
  try {
    data = await api(`/api/review?id=${encodeURIComponent(g.id)}${retry ? "&retry=1" : ""}`);
  } catch (e) {
    if (gen !== state.gen || handleAuth(e)) return;
    $("progress").hidden = true;
    showReviewError(`The review could not start: ${e.message}`, () => loadReview(gen, true));
    return;
  }
  if (gen !== state.gen) return;
  $("review-error").hidden = true;
  if (data.status === "error") {
    $("progress").hidden = true;
    showReviewError(`The review stopped: ${data.error}`, () => loadReview(gen, true));
    return;
  }
  const turns = {};
  for (const t of data.turns || []) turns[t.turn] = t;
  state.review = {
    status: data.status, turns, mistakes: data.mistakes || [],
    done: data.status === "done" ? data.total : data.done, total: data.total,
  };
  if (data.status === "running") {
    $("progress").hidden = false;
    $("progress-text").textContent =
      `Reviewing the game on the PC: ${data.done} of ${data.total} positions (${Math.round(data.seconds)} s). ` +
      "You can step through it meanwhile.";
    $("progress-bar").value = data.total ? data.done / data.total : 0;
    state.pollTimer = setTimeout(() => loadReview(gen), POLL_MS);
  } else {
    $("progress").hidden = true;
  }
  render();
}

function stopPolling() {
  clearTimeout(state.pollTimer);
  state.pollTimer = 0;
}

function setTurn(t) {
  const g = state.game;
  if (!g) return;
  state.turn = Math.max(0, Math.min(g.move_list.length, t));
  history.replaceState(null, "", `#/g/${encodeURIComponent(g.id)}/${state.turn}`);
  render();
}

function step(d) {
  if (state.trying) return;
  setTurn(state.turn + d);
}

$("back").addEventListener("click", () => { location.hash = "#/"; });
$("first").addEventListener("click", () => setTurn(0));
$("prev").addEventListener("click", () => step(-1));
$("next").addEventListener("click", () => step(1));
$("last").addEventListener("click", () => setTurn(Infinity));
$("slider").addEventListener("input", (e) => { if (!state.trying) setTurn(Number(e.target.value)); });
document.addEventListener("keydown", (e) => {
  if ($("view-game").hidden || e.target.matches("input, textarea")) return;
  if (e.key === "ArrowLeft") step(-1);
  else if (e.key === "ArrowRight") step(1);
});

$("best-toggle").addEventListener("click", () => {
  state.showBest = !state.showBest;
  render();
});
$("try-toggle").addEventListener("click", () => {
  if (state.trying) resetTry(); else state.trying = true;
  render();
});
$("try-back").addEventListener("click", () => { resetTry(); render(); });

function resetTry() {
  state.trying = false;
  state.tried = [];
  state.tryResult = null;
  state.tryPending = false;
}

// ---------- Go rules: replay with captures ----------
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
  const libs = new Set();
  while (todo.length) {
    for (const n of neighbours(todo.pop(), size)) {
      const c = stones.get(n);
      if (!c) { if (!libs.has(n)) { libs.add(n); liberties++; } }
      else if (c === colour && !seen.has(n)) { seen.add(n); todo.push(n); }
    }
  }
  return { stones: seen, liberties };
}

// Place a move on a copy of `stones`; null if the point is taken or off the board.
function play(stones, colour, p, size) {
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
  if (!own.liberties) for (const s of own.stones) next.delete(s); // suicide (some rules allow it)
  return next;
}

function replay(g) {
  let stones = new Map();
  for (const c of ["B", "W"]) for (const p of g.setup[c] || []) stones.set(p, c);
  const out = [stones];
  for (const [c, p] of g.move_list) {
    stones = play(stones, c, p, g.size) || stones;
    out.push(stones);
  }
  return out;
}

function toMove(t) {
  const g = state.game;
  if (t < g.move_list.length) return g.move_list[t][0];
  if (t > 0) return g.move_list[t - 1][0] === "B" ? "W" : "B";
  return g.first_player || "B";
}

const other = (c) => (c === "B" ? "W" : "B");

// ---------- try a move ----------
async function tryMove(p) {
  const g = state.game;
  if (state.tryPending) return;
  const base = state.positions[state.turn];
  let stones = base;
  let colour = toMove(state.turn);
  for (const m of state.tried) { stones = play(stones, m.color, m.point, g.size); colour = other(m.color); }
  if (!play(stones, colour, p, g.size)) return; // taken
  state.trying = true;
  state.tried.push({ color: colour, point: p });
  state.tryPending = true;
  state.tryResult = null;
  const gen = state.gen;
  const sent = state.tried.length;
  render();
  try {
    const res = await api("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: g.id, turn: state.turn, moves: state.tried }),
    }, TRY_MS);
    if (gen !== state.gen || !state.trying || state.tried.length !== sent) return;
    state.tryResult = res;
  } catch (e) {
    if (handleAuth(e)) return;
    if (gen !== state.gen || !state.trying || state.tried.length !== sent) return;
    state.tried.pop();
    state.tryResult = { error: e.message };
  } finally {
    if (gen === state.gen && state.tried.length <= sent) state.tryPending = false;
  }
  render();
}

function verdict(res) {
  const lost = res.pointsLost ?? 0;
  const best = res.before && res.before.best && res.before.best[0];
  const bestText = best && best.move !== res.move[1] ? ` The engine's choice: ${best.move}.` : "";
  if (lost < 0.5) return ["verdict-good", "✓ Good move", ` (loses ${lost.toFixed(1)} points).${bestText}`];
  if (lost < 2) return ["verdict-small", "Small loss", `: ${lost.toFixed(1)} points.${bestText}`];
  if (lost < 5) return ["verdict-bad", "✗ Mistake", `: loses ${lost.toFixed(1)} points.${bestText}`];
  return ["verdict-bad", "✗ Big mistake", `: loses ${lost.toFixed(1)} points.${bestText}`];
}

// ---------- drawing ----------
function el(tag, attrs = {}, ...kids) {
  const ns = ["svg", "rect", "line", "circle", "text", "path", "g", "polyline"].includes(tag);
  const e = ns ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  for (const k of kids) e.append(k);
  return e;
}

function fmtLead(lead) {
  return `${lead >= 0 ? "B" : "W"}+${Math.abs(lead).toFixed(1)}`;
}

function fmtWin(wrBlack, colour) {
  const wr = colour === "B" ? wrBlack : 1 - wrBlack;
  return `${colour} ${Math.round(wr * 100)}%`;
}

function render() {
  const g = state.game;
  if (!g) return;
  const t = state.turn;
  const total = g.move_list.length;
  const info = state.review && state.review.turns[t];
  $("slider").value = String(t);
  $("slider").disabled = state.trying;
  for (const id of ["first", "prev"]) $(id).disabled = state.trying || t === 0;
  for (const id of ["next", "last"]) $(id).disabled = state.trying || t === total;
  $("try-toggle").setAttribute("aria-pressed", String(state.trying));
  $("best-toggle").setAttribute("aria-pressed", String(state.showBest));

  // the position shown: the game at turn t, plus any tried moves
  let stones = state.positions[t];
  let shown = info;
  let lastPoint = t > 0 ? g.move_list[t - 1][1] : null;
  const triedNums = new Map();
  if (state.trying) {
    state.tried.forEach((m, i) => {
      stones = play(stones, m.color, m.point, g.size) || stones;
      triedNums.set(m.point, i + 1);
      lastPoint = m.point;
    });
    shown = state.tryResult && !state.tryResult.error ? state.tryResult : (state.tried.length ? null : info);
  }
  const nextMove = !state.trying && t < total ? g.move_list[t] : null;
  const mover = state.trying && state.tried.length ? other(state.tried.at(-1).color) : toMove(t);
  drawBoard(stones, {
    last: lastPoint, next: nextMove && nextMove[1], tried: triedNums,
    best: state.showBest && shown ? shown.best : [], mover,
  });

  // move line and evaluation
  if (state.trying) {
    $("move-info").textContent = state.tried.length
      ? `Trying after move ${t}: ${state.tried.map((m) => `${m.color} ${m.point}`).join(", ")}`
      : `Trying after move ${t}. Tap a point for ${mover}.`;
  } else if (t === 0) {
    $("move-info").textContent = `Start · ${total} moves · ${toMove(0)} to play`;
  } else {
    const [c, p] = g.move_list[t - 1];
    const lost = info && info.pointsLost;
    $("move-info").textContent = `Move ${t} · ${c} ${p}` + (lost ? ` · lost ${lost.toFixed(1)}` : "");
  }
  $("eval-info").textContent = shown ? `${fmtWin(shown.winrate, "B")} · ${fmtLead(shown.scoreLead)}` : "";

  renderTry();
  renderBestList(shown, mover);
  renderMistakes();
  drawGraph();
}

function renderTry() {
  const banner = $("try-banner");
  banner.hidden = !state.trying;
  $("board").classList.toggle("trying", state.trying);
  if (!state.trying) return;
  const p = $("try-text");
  const r = state.tryResult;
  if (state.tryPending) p.textContent = "The engine is looking at your move…";
  else if (r && r.error) p.textContent = `That did not work: ${r.error}`;
  else if (r && r.move) {
    const [cls, head, rest] = verdict(r);
    p.replaceChildren(el("span", { class: cls }, head), rest, " Tap again to continue the line.");
  } else p.textContent = `Tap a point to play ${toMove(state.turn)} there.`;
}

function renderBestList(shown, mover) {
  const list = $("best-list");
  list.replaceChildren();
  if (!shown || !shown.best || !shown.best.length) {
    const msg = state.tryPending ? "Waiting for the engine…"
      : state.review && state.review.status === "running" ? "Not reviewed yet: the review is still running."
      : state.review ? "No moves for this position." : "Loading the review…";
    list.append(el("li", { class: "muted small" }, msg));
    return;
  }
  shown.best.forEach((b, i) => {
    const row = el("button", { class: "row", type: "button" },
      el("span", { class: "rank" }, String(i + 1)),
      el("span", {}, `${b.move} · ${fmtWin(b.winrate, mover)}`),
      el("span", { class: "val" }, fmtLead(b.scoreLead)));
    row.setAttribute("aria-label", `Try ${b.move}`);
    row.addEventListener("click", () => { if (b.move !== "pass") tryMove(b.move); });
    list.append(el("li", {}, row));
  });
}

function renderMistakes() {
  const list = $("mistakes");
  list.replaceChildren();
  const r = state.review;
  if (!r || r.status !== "done") {
    list.append(el("li", { class: "muted small" },
      r ? "Shown when the review is finished." : "Loading the review…"));
    return;
  }
  if (!r.mistakes.length) {
    list.append(el("li", { class: "muted small" }, "No move lost points."));
    return;
  }
  for (const m of r.mistakes) {
    const cls = m.pointsLost >= 5 ? "lost-big" : m.pointsLost >= 2 ? "lost-mid" : "";
    const row = el("button", { class: "row", type: "button" },
      el("span", { class: "rank" }, String(m.turn)),
      el("span", {}, `${m.move[0]} ${m.move[1]}`),
      el("span", { class: `val ${cls}` }, `−${m.pointsLost.toFixed(1)}`));
    row.setAttribute("aria-label", `Move ${m.turn}, ${m.move[0]} ${m.move[1]}, lost ${m.pointsLost} points: show the position before it`);
    if (!state.trying && state.turn === m.turn - 1) row.classList.add("current");
    // jump to the position before the mistake: the engine's choices and the move played (dashed)
    row.addEventListener("click", () => { resetTry(); setTurn(m.turn - 1); scrollToBoard(); });
    list.append(el("li", {}, row));
  }
}

function scrollToBoard() {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  $("board").scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
}

function drawBoard(stones, opt) {
  const g = state.game;
  const n = g.size;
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
    if (!at) continue;
    parts.push(el("circle", { class: c === "B" ? "b" : "w", cx: at[0], cy: at[1], r: 0.47, "stroke-width": 0.04 }));
    const num = opt.tried.get(p);
    if (num) {
      parts.push(el("text", { class: c === "B" ? "num-b" : "num-w", x: at[0], y: at[1], "font-size": 0.5 }, String(num)));
    }
  }
  if (opt.last && xy(opt.last) && !opt.tried.has(opt.last)) {
    const [x, y] = xy(opt.last);
    parts.push(el("circle", { class: "last", cx: x, cy: y, r: 0.22, "stroke-width": 0.09 }));
  }
  (opt.best || []).forEach((b, i) => {
    const at = xy(b.move);
    if (!at || stones.has(b.move)) return;
    const wr = opt.mover === "B" ? b.winrate : 1 - b.winrate;
    parts.push(el("circle", { class: `best${i === 0 ? " top" : ""}`, cx: at[0], cy: at[1], r: 0.46 }));
    parts.push(el("text", { class: "best-label", x: at[0], y: at[1], "font-size": 0.38 }, String(Math.round(wr * 100))));
  });
  if (opt.next && xy(opt.next)) {
    const [x, y] = xy(opt.next);
    parts.push(el("circle", { class: "next", cx: x, cy: y, r: 0.5, "stroke-width": 0.09 }));
  }
  svg.replaceChildren(...parts);
  const where = opt.next ? `; next played: ${opt.next}` : "";
  svg.setAttribute("aria-label", `Go board, ${n} by ${n}, ${stones.size} stones${where}`);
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

function drawGraph() {
  const g = state.game;
  const svg = $("graph");
  const total = g.move_list.length;
  const turns = (state.review && state.review.turns) || {};
  const W = 300;
  const x = (t) => (total ? (t / total) * W : 0);
  const known = Object.values(turns);
  const maxLead = Math.max(5, ...known.map((t) => Math.abs(t.scoreLead)));
  const bw = Math.max(W / (total + 1), 0.5);
  const parts = [el("line", { class: "mid", x1: 0, y1: 50, x2: W, y2: 50 })];
  for (const t of known) {
    const h = (Math.abs(t.scoreLead) / maxLead) * 48;
    const y = t.scoreLead >= 0 ? 50 - h : 50;
    parts.push(el("rect", { class: t.scoreLead >= 0 ? "score-b" : "score-w", x: x(t.turn) - bw / 2, y, width: bw, height: h }));
  }
  let d = "";
  for (let t = 0; t <= total; t++) {
    if (!turns[t]) continue;
    d += `${d ? "L" : "M"}${x(t).toFixed(2)},${((1 - turns[t].winrate) * 100).toFixed(2)}`;
  }
  if (d) parts.push(el("path", { class: "win", d }));
  const cx = x(state.turn);
  parts.push(el("line", { class: "cursor", x1: cx, y1: 0, x2: cx, y2: 100 }));
  svg.replaceChildren(...parts);
}

// ---------- touch: board taps and swipes, graph scrubbing ----------
function boardPoint(ev) {
  const n = state.game.size;
  const r = $("board").getBoundingClientRect();
  const cell = r.width / (n + 1 + PAD);
  const col = Math.round((ev.clientX - r.left) / cell - PAD) - 1;
  const row = n - Math.round((ev.clientY - r.top) / cell);
  if (col < 0 || col >= n || row < 0 || row >= n) return null;
  return pointName(col, row);
}

let press = null;
$("board").addEventListener("pointerdown", (ev) => {
  press = { x: ev.clientX, y: ev.clientY, id: ev.pointerId };
});
$("board").addEventListener("pointercancel", () => { press = null; });
$("board").addEventListener("pointerup", (ev) => {
  if (!press || press.id !== ev.pointerId || !state.game) return;
  const dx = ev.clientX - press.x;
  const dy = ev.clientY - press.y;
  press = null;
  if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.5) {
    if (!state.trying) step(dx < 0 ? 1 : -1); // swipe left: forward
    return;
  }
  if (Math.abs(dx) > 12 || Math.abs(dy) > 12) return; // a scroll, not a tap
  if (state.trying) {
    const p = boardPoint(ev);
    if (p) tryMove(p);
    return;
  }
  const r = $("board").getBoundingClientRect();
  step(ev.clientX - r.left > r.width / 2 ? 1 : -1); // tap the right half: forward
});

function graphJump(ev) {
  if (!state.game || state.trying) return;
  const r = $("graph").getBoundingClientRect();
  const f = Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width));
  setTurn(Math.round(f * state.game.move_list.length));
}
let scrubbing = false;
$("graph").addEventListener("pointerdown", (ev) => { scrubbing = true; graphJump(ev); });
$("graph").addEventListener("pointermove", (ev) => { if (scrubbing) graphJump(ev); });
for (const t of ["pointerup", "pointercancel", "pointerleave"]) {
  $("graph").addEventListener(t, () => { scrubbing = false; });
}

route();

// ---------- add a game ----------
$("add-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const status = $("add-status");
  const file = $("add-file").files[0];
  const text = $("add-text").value.trim();
  if (!file && !text) { status.textContent = "Choose a file or paste the SGF text first."; return; }
  status.textContent = "Saving…";
  try {
    const body = file ? await file.arrayBuffer() : new TextEncoder().encode(text);
    const name = file ? file.name : "pasted game.sgf";
    const res = await api(`/api/games?name=${encodeURIComponent(name)}`, {
      method: "POST", body, headers: { "Content-Type": "application/octet-stream" },
    });
    $("add-file").value = "";
    $("add-text").value = "";
    status.textContent = res.already ? "That game is already in your list." : "Saved.";
    state.games = null;
    await showList(true);
  } catch (e) {
    if (handleAuth(e)) return;
    status.textContent = e.message;
  }
});
