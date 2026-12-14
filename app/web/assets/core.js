// Small helpers every page uses.
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const money = (n) => `AED ${Number(n || 0).toLocaleString("en-US")}`;
export const num = (n) => Number(n || 0).toLocaleString("en-US");
export const state = { me: null, onLogin: null };

export async function api(path, body, method) {
  const opt = { method: method || (body === undefined ? "GET" : "POST"), headers: {}, credentials: "same-origin" };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (r.status === 401 && path !== "/api/login") { if (state.onLogin) state.onLogin(); throw new Error("Please sign in."); }
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) throw new Error((data && typeof data.detail === "string" && data.detail) || "Something went wrong. Please try again.");
  return data;
}

let toastTimer;
export function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}

export function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 14) return `${Math.floor(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}
export const when = (iso) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
export const heatChip = (h) => (h ? `<span class="chip ${esc(h)}">${esc(h[0].toUpperCase() + h.slice(1))}</span>` : "");
export const sampleChip = (x) => (x ? '<span class="chip">Sample</span>' : "");
export const head = (title, sub, extra = "") => `<div class="head"><h1>${esc(title)}</h1><span class="grow"></span>${extra}<p>${esc(sub)}</p></div>`;

export function drawer(html) {
  $("#drawer-body").innerHTML = html;
  $("#drawer").hidden = false;
  return $("#drawer-body");
}
export function closeDrawer() { $("#drawer").hidden = true; $("#drawer-body").innerHTML = ""; }

// run fn now and show a short problem under the button when it fails
export async function press(btn, fn) {
  const old = btn.textContent;
  btn.disabled = true;
  try { await fn(); } catch (e) { toast(e.message); } finally { btn.disabled = false; btn.textContent = old; }
}
