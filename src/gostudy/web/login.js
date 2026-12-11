"use strict";
// The token prompt: the only page served before the token. A right token sets the cookie that
// opens the rest, and is kept (as the page itself reads it) in localStorage.
const TOKEN_KEY = "gostudy.token";
const form = document.getElementById("login-form");
const input = document.getElementById("token-input");
const err = document.getElementById("login-error");

async function login(value) {
  const resp = await fetch("/api/login", { method: "POST", headers: { "X-Token": value } });
  if (resp.status === 429) throw new Error("Too many wrong tokens: try again in an hour.");
  if (!resp.ok) throw new Error("The access token was not accepted.");
  localStorage.setItem(TOKEN_KEY, value);
  location.reload();
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  err.hidden = true;
  try {
    await login(input.value.trim());
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
    input.focus();
  }
});

// A phone that already holds the token (from before the cookie) signs in by itself.
const saved = localStorage.getItem(TOKEN_KEY);
if (saved) login(saved).catch(() => localStorage.removeItem(TOKEN_KEY));
