// Finance Car AI CRM: the shell, the dashboard, the pipeline, the WhatsApp agent and the stock.
import { $, $$, api, esc, money, num, state, toast, ago, when, heatChip, sampleChip, head, drawer, closeDrawer, press } from "./core.js";
import { estimatePage, finderPage, emailsPage, followupsPage, settingsPage } from "./pages.js";
import { callsPage } from "./calls.js";

const ICON = {
  dashboard: "M4 13h6V4H4zM14 20h6v-9h-6zM4 20h6v-3H4zM14 7h6V4h-6z", pipeline: "M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v6h-4z",
  whatsapp: "M4 20l1.5-4.5A8 8 0 1 1 9 19zM9 10c0 3 2 5 5 5", stock: "M3 13l2-5a2 2 0 0 1 2-1h10a2 2 0 0 1 2 1l2 5v5h-3v-2H6v2H3zM6.5 14.5h.01M17.5 14.5h.01",
  estimate: "M12 3v18M16 7H10a2.5 2.5 0 0 0 0 5h4a2.5 2.5 0 0 1 0 5H8", finder: "M12 21s-6-5.5-6-10a6 6 0 1 1 12 0c0 4.5-6 10-6 10zM12 13a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  emails: "M4 6h16v12H4zM4 7l8 6 8-6", calls: "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a1 1 0 0 1-1 1A15 15 0 0 1 4 5a1 1 0 0 1 1-1z",
  followups: "M12 7v5l3 2M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18z", settings: "M4 7h10M18 7h2M4 12h4M12 12h8M4 17h12M20 17h0M16 5v4M10 10v4M18 15v4",
};
const PAGES = [["dashboard", "Dashboard"], ["pipeline", "Pipeline"], ["whatsapp", "WhatsApp agent"], ["stock", "Stock"], ["estimate", "Price estimate"],
  ["finder", "Lead finder"], ["emails", "Emails"], ["calls", "AI calls"], ["followups", "Follow-ups"], ["settings", "Settings"]];
const DRAW = { dashboard, pipeline, whatsapp, stock, estimate: estimatePage, finder: finderPage, emails: emailsPage, calls: callsPage, followups: followupsPage, settings: settingsPage };
const main = $("#main");
let page = "dashboard";

export function go(name, arg) {
  page = DRAW[name] ? name : "dashboard";
  history.replaceState(null, "", `?page=${page}`);
  $$("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.page === page));
  $("#nav").classList.remove("open"); $("#shade").hidden = true;
  closeDrawer();
  main.innerHTML = '<p class="muted">Loading...</p>';
  window.scrollTo(0, 0);
  DRAW[page](main, arg).catch((e) => { main.innerHTML = `<p class="say bad">${esc(e.message)}</p>`; });
}

// ------------------------------------------------------------------ dashboard
async function dashboard(el) {
  const d = await api("/api/dashboard");
  const n = d.numbers;
  const top = Math.max(1, ...d.sources.map((s) => s.count));
  const tile = (v, label, cls = "") => `<div class="tile ${cls}"><b>${num(v)}</b><span>${esc(label)}</span></div>`;
  el.innerHTML = head("Dashboard", "What the AI did for the showroom, today and so far.")
    + `<div class="grid tiles">${tile(n.new_today, "New leads today", "red")}${tile(n.hot, "Hot leads open", "red")}${tile(n.drives, "Test drives booked")}${tile(n.estimates, "Price estimates")}
      ${tile(n.calls, "Calls made")}${tile(n.emails_sent, "Emails sent")}${tile(n.emails_opened, "Emails opened")}${tile(n.emails_replied, "Emails replied")}</div>
    <div class="grid cols-2" style="margin-top:14px">
      <div class="card"><h2>Where leads come from</h2><p class="muted small" style="margin-bottom:12px">All ${num(n.leads)} leads, by source.</p>
        <div class="bars" role="img" aria-label="Leads by source">${d.sources.map((s) => `<div class="bar-row" title="${esc(s.name)}: ${s.count} leads (${Math.round((s.count / n.leads) * 100)}%)">
          <span>${esc(s.name)}</span><div class="track"><div class="fill" style="width:${(s.count / top) * 100}%"></div></div><span class="val">${s.count}</span></div>`).join("")}</div></div>
      <div class="card"><h2>Pipeline now</h2><p class="muted small" style="margin-bottom:12px">Leads in each stage.</p>
        <div class="funnel">${d.stages.map((s) => `<div><b>${s.count}</b><span>${esc(s.name)}</span></div>`).join("")}</div>
        <p style="margin-top:12px"><button class="btn small" data-go="pipeline">Open the pipeline</button></p></div>
      <div class="card"><h2>Hot leads to call first</h2><div class="list">${d.hot.map((x) => `<div class="clickable" data-lead="${x.id}"><div class="who"><b>${esc(x.name)}</b>
        <span class="muted small">${esc(x.car || x.kind)} · ${esc(x.source)}</span></div>${heatChip(x.heat)}</div>`).join("") || '<p class="muted">No hot leads right now.</p>'}</div></div>
      <div class="card"><h2>Next test drives</h2><div class="list">${d.drives.map((t) => `<div><div class="who"><b>${esc(t.name)}</b><span class="muted small">${esc(t.car)}</span></div>
        <span class="chip">${esc(t.day_words)} ${esc(t.time)}</span></div>`).join("") || '<p class="muted">None booked.</p>'}</div></div>
    </div>
    ${d.report ? `<div class="card" style="margin-top:14px"><h2>Daily report to the owner</h2><p class="muted small">Sent every evening. Latest: ${esc(d.report.day)} (${esc(d.report.sent_to)}).</p>
      <pre style="margin-top:10px">${esc(d.report.text)}</pre></div>` : ""}`;
  $$("[data-go]", el).forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
  $$("[data-lead]", el).forEach((b) => b.addEventListener("click", () => openLead(b.dataset.lead)));
}

// ------------------------------------------------------------------ pipeline
let leadData = null, leadKind = "all";
async function pipeline(el) {
  leadData = await api("/api/leads");
  el.innerHTML = head("Pipeline", "Buyers and sellers, from first message to deal. Press a lead to see its full history.",
    '<button class="btn primary" id="add-lead">Add a lead</button>')
    + `<div class="tabs" style="margin-bottom:12px">${[["all", "All"], ["buyer", "Buyers"], ["seller", "Sellers"]].map(([k, t]) => `<button data-kind="${k}">${t}</button>`).join("")}</div><div id="board" class="board"></div>`;
  $$("[data-kind]", el).forEach((b) => b.addEventListener("click", () => { leadKind = b.dataset.kind; drawBoard(); }));
  $("#add-lead").addEventListener("click", addLead);
  drawBoard();
}
function drawBoard() {
  $$("[data-kind]").forEach((b) => b.classList.toggle("on", b.dataset.kind === leadKind));
  const rows = leadData.leads.filter((x) => leadKind === "all" || x.kind === leadKind);
  $("#board").innerHTML = leadData.stages.map((s) => {
    const mine = rows.filter((x) => x.stage === s.key);
    return `<div class="col"><h3><span>${esc(s.name)}</span><span>${mine.length}</span></h3>${mine.map((x) => `<button class="lead" data-lead="${x.id}"><b>${esc(x.name || "No name yet")}</b>
      <span>${esc(x.car || "Car not known yet")}</span><div class="row"><span class="chip">${x.kind === "seller" ? "Seller" : "Buyer"}</span><span class="chip">${esc(x.source)}</span>${heatChip(x.heat)}</div>
      <span style="margin-top:4px">${esc(ago(x.at))}</span></button>`).join("")}</div>`;
  }).join("");
  $$("#board [data-lead]").forEach((b) => b.addEventListener("click", () => openLead(b.dataset.lead)));
}
function addLead() {
  const box = drawer(`<h2>Add a lead</h2><form id="lead-form" class="stack" style="margin-top:14px">
    <label>Name<input name="name" required maxlength="120"></label><label>Phone<input name="phone" placeholder="050 123 4567"></label>
    <label>Buyer or seller<select name="kind"><option value="buyer">Buyer</option><option value="seller">Seller</option></select></label>
    <label>Car wanted, or car to sell<input name="car" maxlength="200"></label>
    <label>Source<select name="source">${leadData.sources.map((s) => `<option${s === "Walk-in" ? " selected" : ""}>${esc(s)}</option>`).join("")}</select></label>
    <button class="btn primary wide">Save lead</button></form>`);
  $("#lead-form", box).addEventListener("submit", (ev) => {
    ev.preventDefault();
    press(ev.target.querySelector("button"), async () => {
      await api("/api/leads", Object.fromEntries(new FormData(ev.target)));
      toast("Lead saved."); closeDrawer(); if (page === "pipeline") go("pipeline");
    });
  });
}
export async function openLead(id) {
  let x;
  try { x = await api(`/api/leads/${id}`); } catch (e) { toast(e.message); return; }
  const stages = (leadData || await api("/api/leads")).stages;
  const box = drawer(`<h2>${esc(x.name || "No name yet")} ${sampleChip(x.sample)}</h2>
    <p class="muted">${x.kind === "seller" ? "Seller" : "Buyer"} · ${esc(x.source)} · ${esc(when(x.at))}</p>
    <div class="stack" style="margin-top:12px">
      <div class="card"><p><b>Phone:</b> ${esc(x.phone || "not known yet")}</p><p><b>${x.kind === "seller" ? "Car to sell" : "Car wanted"}:</b> ${esc(x.car || "not known yet")}</p>
        <p><b>Score:</b> ${heatChip(x.heat) || "not scored yet"} <span class="muted small">${esc(x.reason)}</span></p></div>
      <div class="form"><label>Stage<select id="lead-stage">${stages.map((s) => `<option value="${s.key}"${s.key === x.stage ? " selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
        <label>Score<select id="lead-heat"><option value="">Not scored</option>${["hot", "warm", "cold"].map((h) => `<option${h === x.heat ? " selected" : ""}>${h}</option>`).join("")}</select></label></div>
      <div class="row"><button class="btn primary" id="lead-call">Call this lead</button>${x.thread ? '<button class="btn" id="lead-chat">Open chat</button>' : ""}</div>
      <label>Add a note<textarea id="lead-note" rows="2"></textarea></label><button class="btn small" id="lead-note-save">Save note</button>
      ${x.drives.length ? `<div><h3>Test drives</h3>${x.drives.map((t) => `<p class="small">${esc(t.code)}: ${esc(t.car)}, ${esc(t.day_words)} at ${esc(t.time)}</p>`).join("")}</div>` : ""}
      ${x.calls.length ? `<div><h3>Calls</h3>${x.calls.map((c) => `<p class="small">${esc(when(c.at))}: ${esc(c.summary || "No summary yet")}</p>`).join("")}</div>` : ""}
      <div><h3>Full history</h3><div class="history">${x.history.map((e) => `<div class="${esc(e.kind)}">${esc(e.text)}<time>${esc(when(e.at))}</time></div>`).join("")}</div></div>
    </div>`);
  const change = async (body) => { await api(`/api/leads/${id}`, body); if (page === "pipeline") { leadData = await api("/api/leads"); drawBoard(); } openLead(id); };
  $("#lead-stage", box).addEventListener("change", (e) => change({ stage: e.target.value }).catch((er) => toast(er.message)));
  $("#lead-heat", box).addEventListener("change", (e) => e.target.value && change({ heat: e.target.value }).catch((er) => toast(er.message)));
  $("#lead-note-save", box).addEventListener("click", (e) => press(e.target, () => change({ note: $("#lead-note", box).value })));
  $("#lead-call", box).addEventListener("click", () => { closeDrawer(); go("calls", x); });
  if (x.thread) $("#lead-chat", box).addEventListener("click", () => { closeDrawer(); go("whatsapp", x.thread); });
}

// ------------------------------------------------------------------ WhatsApp agent
const QUICK = ["Do you have any Tesla?", "What electric cars under AED 150,000?", "I want to sell my car", "Can I test drive the BMW i4 tomorrow?", "مرحبا، هل عندكم سيارات كهربائية؟"];
let thread = "";
function newThread() {
  const a = new Uint8Array(12); crypto.getRandomValues(a);
  thread = "test:" + [...a].map((b) => b.toString(16).padStart(2, "0")).join("");
  localStorage.setItem("fc_thread", thread);
}
function bubble(m) {
  if (m.kind === "cars") return (m.data.cars || []).map((c) => `<div class="msg card-msg"><img src="${esc(c.photo)}" alt="${esc(c.title)}" loading="lazy"><div><b>${esc(c.title)}</b>
    <span class="price">${esc(c.price_text)}</span><br><span class="small muted">${esc(c.ref)} · ${num(c.km)} km · ${esc(c.fuel)} · ${esc(c.colour)}</span></div></div>`).join("");
  if (m.kind === "drive") return `<div class="msg card-msg"><div><b>Test drive booked</b>${esc(m.data.title)}<br>${esc(m.data.day)} at ${esc(m.data.time)}<br><span class="small muted">${esc(m.data.code)} · ${esc(m.data.name)}</span></div></div>`;
  if (m.kind === "estimate") return `<div class="msg card-msg"><div><b>Early price estimate</b>${esc(m.data.car)}<br><span class="price">${esc(m.data.range)}</span><br><span class="small muted">${esc(m.data.confidence)} confidence · final offer after inspection</span></div></div>`;
  return `<div class="msg ${m.role === "customer" ? "customer" : ""} ${m.kind === "notice" ? "notice" : ""}" dir="auto">${esc(m.text)}</div>`;
}
async function whatsapp(el, openThread) {
  const d = await api("/api/chats");
  thread = localStorage.getItem("fc_thread") || "";
  if (!/^test:[A-Za-z0-9_-]{8,40}$/.test(thread)) newThread();
  let showing = openThread || thread;
  el.innerHTML = head("WhatsApp AI agent", "The AI answers every WhatsApp message in English and Arabic, shares stock with photos and prices, values cars for sellers, books test drives and sends hot leads to the team.")
    + (d.whatsapp_on ? '<p class="say good" style="margin-bottom:12px">WhatsApp is connected: real messages are answered and shown here.</p>'
      : '<p class="say" style="margin-bottom:12px">WhatsApp is not connected yet, so use the test chat: it is the same AI agent. Sample chats show what real ones look like.</p>')
    + (d.ai_on ? "" : '<p class="say bad" style="margin-bottom:12px">The AI key is not set on the server yet, so the agent cannot answer.</p>')
    + `<div class="wa"><div class="card" style="padding:8px 14px"><div class="row" style="padding:8px 0"><h2>Chats</h2><span class="grow"></span><button class="btn small primary" id="new-chat">New test chat</button></div>
      <div class="list" id="chat-list"></div></div>
      <div class="phone"><div class="phone-top"><div class="dot">FC</div><div><b id="chat-name"></b><span id="chat-sub"></span></div></div><div class="msgs" id="msgs"></div>
      <div class="quick" id="quick">${QUICK.map((q) => `<button dir="auto">${esc(q)}</button>`).join("")}</div>
      <form class="send" id="send"><input id="send-text" maxlength="800" placeholder="Write as a customer..." autocomplete="off" dir="auto"><button class="btn primary">Send</button></form></div></div>`;
  const msgs = $("#msgs");
  const add = (rows) => { msgs.insertAdjacentHTML("beforeend", rows.map(bubble).join("")); msgs.scrollTop = msgs.scrollHeight; };
  const list = (chats) => {
    const rows = chats.some((c) => c.thread === thread) ? chats : [{ thread, name: "Test customer", last: "Chat as a customer", where: "Test chat", at: "" }, ...chats];
    $("#chat-list").innerHTML = rows.map((c) => `<div class="clickable" data-thread="${esc(c.thread)}" style="${c.thread === showing ? "background:var(--soft)" : ""}"><div class="who"><b>${esc(c.name)}</b>
      <span class="muted small" dir="auto">${esc(c.last)}</span></div><span class="chip ${c.where === "WhatsApp" ? "good" : ""}">${esc(c.where)}</span></div>`).join("");
    $$("#chat-list [data-thread]").forEach((b) => b.addEventListener("click", () => { showing = b.dataset.thread; show(); list(rows); }));
  };
  async function show() {
    const mine = showing === thread;
    const c = await api(`/api/chats/${encodeURIComponent(showing)}`);
    $("#chat-name").textContent = mine ? `${state.me.agent}, ${state.me.shop}` : (c.lead && c.lead.name) || "Customer";
    $("#chat-sub").textContent = mine ? "Test chat: you are the customer" : "Read only: a customer's chat with the AI";
    msgs.innerHTML = "";
    add(mine && !c.messages.length ? [{ role: "ai", kind: "text", text: state.me.greeting }] : c.messages);
    $("#send").hidden = !mine; $("#quick").hidden = !mine;
  }
  async function send(text) {
    if (!text.trim()) return;
    add([{ role: "customer", kind: "text", text }]);
    msgs.insertAdjacentHTML("beforeend", '<div class="msg" id="typing">typing...</div>'); msgs.scrollTop = msgs.scrollHeight;
    $("#send-text").value = "";
    try {
      const r = await api("/api/chat/send", { thread, text });
      $("#typing")?.remove();
      add(r.messages.slice(1));
    } catch (e) { $("#typing")?.remove(); add([{ role: "ai", kind: "notice", text: e.message }]); }
  }
  $("#send").addEventListener("submit", (ev) => { ev.preventDefault(); send($("#send-text").value); });
  $$("#quick button").forEach((b) => b.addEventListener("click", () => send(b.textContent)));
  $("#new-chat").addEventListener("click", () => { newThread(); showing = thread; show(); list(d.chats); });
  list(d.chats);
  await show();
}

// ------------------------------------------------------------------ stock
async function stock(el) {
  const d = await api("/api/stock");
  el.innerHTML = head("Stock", "12 sample cars. The AI only ever offers these cars at these prices, on WhatsApp and on calls.")
    + `<div class="grid cols-3">${d.cars.map((c) => `<div class="car"><img src="${esc(c.photo)}" alt="${esc(c.title)}" loading="lazy"><div><div class="row"><h3>${esc(c.title)}</h3><span class="grow"></span>
      <span class="chip ${c.status === "available" ? "good" : "warm"}">${c.status === "available" ? "Available" : "Reserved"}</span></div>
      <p class="price">${esc(c.price_text)}</p><p class="muted small">${esc(c.ref)} · ${num(c.km)} km · ${esc(c.fuel)} · ${esc(c.body)} · ${esc(c.colour)} · ${esc(c.spec)}</p>
      <p class="small">${esc(c.extra)}</p></div></div>`).join("")}</div>`;
}

// ------------------------------------------------------------------ start
function showLogin() { $("#app").hidden = true; $("#login").hidden = false; }
state.onLogin = showLogin;
async function start() {
  state.me = await api("/api/me");
  if (!state.me.in) { showLogin(); return; }
  $("#login").hidden = true; $("#app").hidden = false;
  $("#go-link").href = state.me.greatodeal_url;
  $("#go-wa").href = `https://wa.me/${state.me.greatodeal_whatsapp}`;
  $("#nav").innerHTML = PAGES.map(([k, t]) => `<button data-page="${k}"><svg viewBox="0 0 24 24"><path d="${ICON[k]}"/></svg>${esc(t)}</button>`).join("");
  $$("#nav button").forEach((b) => b.addEventListener("click", () => go(b.dataset.page)));
  const q = new URLSearchParams(location.search);
  if (q.get("mail")) toast(q.get("mail") === "1" ? "Email account connected." : "The email sign-in did not finish. Please try again.");
  go(q.get("page") || "dashboard");
}
$("#login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const say = $("#login-say");
  say.hidden = true;
  try { await api("/api/login", { email: $("#login-email").value, password: $("#login-password").value }); await start(); }
  catch (e) { say.textContent = e.message; say.hidden = false; }
});
$("#logout").addEventListener("click", async () => { await api("/api/logout", {}); location.href = "/"; });
$("#menu-btn").addEventListener("click", () => { $("#nav").classList.toggle("open"); $("#shade").hidden = !$("#nav").classList.contains("open"); });
$("#shade").addEventListener("click", () => { $("#nav").classList.remove("open"); $("#shade").hidden = true; });
$("#drawer-x").addEventListener("click", closeDrawer);
window.fcGo = go; window.fcLead = openLead;
start().catch((e) => { document.body.insertAdjacentHTML("beforeend", `<p class="say bad" style="margin:20px">${esc(e.message)}</p>`); });
export { money };
