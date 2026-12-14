// Price estimate, lead finder, emails, follow-ups and settings.
import { $, $$, api, esc, money, num, toast, when, ago, sampleChip, head, drawer, closeDrawer, press } from "./core.js";

const go = (name, arg) => window.fcGo(name, arg);
const CHIP = { replied: "good", clicked: "warm", opened: "cold", unsubscribed: "bad" };
const statusChip = (s) => `<span class="chip ${CHIP[s] || ""}">${esc(s[0].toUpperCase() + s.slice(1))}</span>`;
const place = (b) => [b.area, b.city].filter(Boolean).join(", ");

// ------------------------------------------------------------------ price estimate
function result(r) {
  const facts = r.facts || {};
  const known = [facts.name, facts.body, facts.fuel, facts.drive].filter(Boolean).join(" · ");
  const rows = (r.similar || []).map((c) => `<tr class="${c.used ? "" : "off"}"><td>${esc(c.car)}</td><td>${c.from === "sale" ? "Our past sale" : esc(c.who)}</td>
    <td class="num">${c.km ? num(c.km) : "-"}</td><td class="num">${num(c.price)}</td><td class="num">${num(c.adjusted)}</td><td>${c.used ? "Used" : "Left out"}</td></tr>`).join("");
  let checked = "";
  if (facts.sources && facts.sources.length) {
    const tail = known ? `: ${esc(known)}` : facts.found === false ? ": this model and year was not found there, so check the details" : "";
    checked = `<p class="muted small" style="margin-top:8px">Car checked with ${esc(facts.sources.join(" and "))}${tail}.</p>`;
  }
  const top = r.ok
    ? `<p class="range">${money(r.low)} to ${money(r.high)}</p><p><span class="chip ${{ high: "good", medium: "warm", low: "cold" }[r.confidence]}">${esc(r.confidence)} confidence</span>
       <span class="muted small">Middle price ${money(r.mid)}</span></p>`
    : '<p class="say bad" style="margin:8px 0">Not enough similar cars for a fair estimate.</p>';
  const table = rows ? `<div class="table-wrap" style="margin-top:12px"><table><tr><th>Similar car</th><th>From</th><th class="num">Km</th><th class="num">Price (AED)</th>
    <th class="num">Moved to this car</th><th></th></tr>${rows}</table></div>` : "";
  return `<div class="card"><p class="muted small">${esc(r.car)} · ${num(r.km)} km · ${esc(r.condition)} · ${r.spec === "import" ? "Import" : "GCC"}</p>
    ${top}<p style="margin-top:10px">${esc(r.reason)}</p>${checked}${table}</div>`;
}

export async function estimatePage(el) {
  const d = await api("/api/estimates");
  el.innerHTML = head("AI price estimate", "For a car someone wants to sell. A range in AED, a confidence level and a short reason. The AI gives the same estimate to sellers on WhatsApp and on calls.")
    + `<form id="est-form" class="card form"><label>Make<input name="make" list="makes" required placeholder="Tesla"><datalist id="makes">${d.makes.map((m) => `<option>${esc(m)}</option>`).join("")}</datalist></label>
      <label>Model<input name="model" required placeholder="Model 3"></label><label>Year<input name="year" type="number" min="1995" max="2035" required placeholder="2021"></label>
      <label>Km driven<input name="km" type="number" min="0" max="900000" required placeholder="60000"></label>
      <label>Condition<select name="condition"><option>excellent</option><option selected>good</option><option>fair</option><option>poor</option></select></label>
      <label>Specs<select name="spec"><option value="gcc">GCC</option><option value="import">Import</option></select></label><button class="btn primary">Estimate</button></form>
    <div id="est-result" style="margin-top:14px"></div>
    <div class="card" style="margin-top:14px"><h2>How the price is worked out</h2><ol class="small" style="margin:8px 0 0;padding-left:20px">
      <li>The car is checked with free car databases (NHTSA vPIC, and CarQuery when it answers).</li>
      <li>Similar cars are collected: asking prices from other dealers' websites found by the lead finder, and your own past sales.</li>
      <li>Each price is moved to the seller's car: ${d.rules.year}% per model year, ${d.rules.km}% per 10,000 km. ${d.rules.asking}% comes off asking prices, because cars sell for less than dealers ask.</li>
      <li>Prices far from the others are left out. Then the middle price is moved for condition and for import specs (${d.rules.import}% less than GCC).</li></ol>
      <p class="muted small" style="margin-top:8px">In this demo the other dealers' prices and the past sales are sample data.</p></div>
    <h2 style="margin:20px 0 10px">Estimates so far</h2><div class="table-wrap"><table><tr><th>Car</th><th class="num">Km</th><th>Range</th><th>Confidence</th><th>When</th></tr>
      ${d.estimates.map((e, i) => `<tr class="clickable" data-est="${i}"><td>${esc(e.car)} ${sampleChip(e.sample)}</td><td class="num">${num(e.km)}</td>
        <td>${money(e.low)} to ${money(e.high)}</td><td>${esc(e.confidence)}</td><td>${esc(ago(e.at))}</td></tr>`).join("")}</table></div>`;
  $("#est-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = Object.fromEntries(new FormData(ev.target));
    press(ev.target.querySelector("button"), async () => {
      $("#est-result").innerHTML = result(await api("/api/estimate", { ...f, year: Number(f.year), km: Number(f.km) }));
    });
  });
  $$("[data-est]", el).forEach((tr) => tr.addEventListener("click", () => {
    $("#est-result").innerHTML = result(d.estimates[tr.dataset.est]);
    $("#est-result").scrollIntoView({ block: "center", behavior: "smooth" });
  }));
}

// ------------------------------------------------------------------ lead finder
let L = null, map = null, layer = null, chosen = new Set(), fKind = "", fCity = "";
function leaflet() {
  if (L) return Promise.resolve();
  return new Promise((ok, bad) => {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
    document.head.append(css);
    const js = document.createElement("script");
    js.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
    js.onload = () => { L = window.L; ok(); };
    js.onerror = () => bad(new Error("The map could not load."));
    document.head.append(js);
  });
}
const COLOUR = { rental: "#EE2121", leasing: "#a86400", office: "#2b62b5", garage: "#54595F", dealer: "#1c8a4b" };
const TICK = 'style="width:auto;min-height:0;margin:0"';

export async function finderPage(el) {
  const d = await api("/api/businesses");
  chosen = new Set(); map = null;
  const opts = (o, any) => `<option value="">${any}</option>${Object.entries(o).map(([k, v]) => `<option value="${esc(k)}">${esc(typeof v === "string" ? v : k)}</option>`).join("")}`;
  const legend = Object.entries(d.kinds).map(([k, v]) => `<span style="white-space:nowrap"><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${COLOUR[k]}"></span> ${esc(v)}</span>`).join(" &nbsp; ");
  el.innerHTML = head("Lead finder", "Finds car rental and leasing companies, corporate offices, garages and other dealers in Dubai, Abu Dhabi and Sharjah from map data, reads each public website for a contact email, and removes duplicates.")
    + `<div class="card"><h2>How it works</h2><ol class="steps">
      <li><b>Search.</b> Pick a city and a kind of business. The system asks the map services and brings back name, phone, website, area and map pin.</li>
      <li><b>Duplicates go.</b> The same business from two map services is kept once.</li>
      <li><b>Read websites.</b> Press "Read websites for emails". It opens each business's public website and finds a contact email. For other car dealers it also reads the cars and prices they show, which the price estimate uses.</li>
      <li><b>Email them.</b> Tick the businesses you want and press "Email the chosen ones". The AI writes a personal email for each.</li></ol></div>
    <div class="card"><div class="form"><label>City<select id="f-city">${Object.keys(d.cities).map((c) => `<option>${esc(c)}</option>`).join("")}</select></label>
      <label>Kind of business<select id="f-kind">${Object.entries(d.kinds).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      <label>Map source<select id="f-source"><option value="all">All connected</option>${d.sources.map((s) => `<option value="${s.key}"${s.on ? "" : " disabled"}>${esc(s.name)}${s.on ? "" : " (not connected)"}</option>`).join("")}</select></label>
      <button class="btn primary" id="f-search">Search</button></div>
      <p class="muted small" style="margin-top:10px">Free limits used today: ${d.sources.map((s) => `${esc(s.name)} ${num(s.used)} of ${num(s.limit)}${s.on ? "" : " (not connected)"}`).join(" · ")}. Searching stops before a free limit is passed.</p>
      ${d.sources.some((s) => !s.on) ? '<p class="muted small" style="margin-top:6px">TomTom and Geoapify give the steadiest results. Add their free keys in Settings. OpenStreetMap needs no key, but its free servers are often busy.</p>' : ""}
      <p id="f-say" class="say" style="margin-top:10px" hidden></p></div>
    <div id="map" style="margin-top:14px"></div>
    <p class="muted small" style="margin-top:8px">${legend}. Map data from OpenStreetMap, TomTom and Geoapify. The 30 businesses marked Sample are made up.</p>
    <div class="row" style="margin:14px 0 10px"><h2>Businesses</h2><span class="chip" id="f-count"></span><span class="grow"></span>
      <select id="t-city" style="width:auto;margin:0" aria-label="City">${opts(d.cities, "All cities")}</select><select id="t-kind" style="width:auto;margin:0" aria-label="Kind">${opts(d.kinds, "All kinds")}</select>
      <button class="btn small" id="f-read">Read websites for emails</button><button class="btn small primary" id="f-campaign">Email the chosen ones</button></div>
    <div class="table-wrap"><table id="f-table"></table></div>`;
  let rows = d.businesses;
  const shown = () => rows.filter((b) => (!fCity || b.city === fCity) && (!fKind || b.kind === fKind));
  function draw() {
    const list = shown();
    $("#f-count").textContent = `${list.length} shown`;
    $("#f-table").innerHTML = `<tr><th><input type="checkbox" id="f-all" ${TICK} aria-label="Choose all"></th><th>Name</th><th>Kind</th><th>Area</th><th>Phone</th><th>Email</th><th>Website</th><th>Source</th><th>Emails</th></tr>${
      list.map((b) => `<tr><td><input type="checkbox" data-pick="${b.id}" ${chosen.has(b.id) ? "checked" : ""} ${TICK} aria-label="Choose ${esc(b.name)}"></td>
        <td><b>${esc(b.name)}</b> ${sampleChip(b.sample)}</td><td>${esc(b.kind_name)}</td><td>${esc(place(b))}</td><td>${esc(b.phone || "-")}</td>
        <td>${b.email ? esc(b.email) : `<span class="muted">${esc(b.note || (b.scanned ? "none found" : "not read yet"))}</span>`}</td>
        <td>${b.website ? `<a href="${esc(b.website)}" target="_blank" rel="noopener noreferrer">${esc(b.website.replace(/^https?:\/\//, ""))}</a>` : "-"}</td>
        <td>${esc(b.source)}</td><td>${statusChip(b.status)}</td></tr>`).join("")}`;
    $$("[data-pick]").forEach((c) => c.addEventListener("change", () => { const id = Number(c.dataset.pick); if (c.checked) chosen.add(id); else chosen.delete(id); }));
    $("#f-all").addEventListener("change", (e) => { list.forEach((b) => (e.target.checked ? chosen.add(b.id) : chosen.delete(b.id))); draw(); });
    if (!map) return;
    layer.clearLayers();
    const pins = list.filter((b) => b.lat && b.lng);
    pins.forEach((b) => L.circleMarker([b.lat, b.lng], { radius: 7, color: "#fff", weight: 2, fillColor: COLOUR[b.kind] || "#54595F", fillOpacity: 1 }).addTo(layer)
      .bindPopup(`<b>${esc(b.name)}</b><br>${esc(b.kind_name)}<br>${esc(place(b))}${b.phone ? `<br>${esc(b.phone)}` : ""}`));
    if (pins.length) map.fitBounds(L.latLngBounds(pins.map((b) => [b.lat, b.lng])).pad(0.15), { maxZoom: 13, animate: false });
  }
  $("#t-city").value = fCity; $("#t-kind").value = fKind;
  $("#t-city").addEventListener("change", (e) => { fCity = e.target.value; draw(); });
  $("#t-kind").addEventListener("change", (e) => { fKind = e.target.value; draw(); });
  draw();
  leaflet().then(() => {
    if (!$("#map")) return;
    map = L.map("map", { scrollWheelZoom: false }).setView([25.2, 55.27], 9);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
    layer = L.layerGroup().addTo(map);
    draw();
  }).catch((e) => { if ($("#map")) $("#map").innerHTML = `<p class="say bad">${esc(e.message)}</p>`; });
  const say = (t, bad) => { const s = $("#f-say"); s.textContent = t; s.hidden = false; s.className = `say${bad ? " bad" : " good"}`; };
  $("#f-search").addEventListener("click", (ev) => press(ev.target, async () => {
    ev.target.textContent = "Searching...";
    try {
      const r = await api("/api/finder/search", { city: $("#f-city").value, kind: $("#f-kind").value, source: $("#f-source").value });
      const each = Object.entries(r.sources).map(([k, v]) => `${k}: ${v.replace(/\.$/, "")}`).join(". ");
      if (r.found) say(`${r.found} found, ${r.added} new, ${r.same} already known or duplicate. ${each}.`);
      else say(`Nothing came back this time. ${each}.`, true);
      rows = (await api("/api/businesses")).businesses;
      fCity = $("#f-city").value; fKind = $("#f-kind").value;
      $("#t-city").value = fCity; $("#t-kind").value = fKind;
      draw();
    } catch (e) { say(e.message, true); }
  }));
  $("#f-read").addEventListener("click", (ev) => press(ev.target, async () => {
    const todo = shown().filter((b) => !b.sample && !b.scanned && b.website && (!chosen.size || chosen.has(b.id))).slice(0, 40);
    if (!todo.length) { toast("Nothing to read: every real business with a website is already read. Sample businesses are not read."); return; }
    let found = 0;
    for (let i = 0; i < todo.length; i += 1) {
      ev.target.textContent = `Reading ${i + 1} of ${todo.length}...`;
      try {
        const b = await api(`/api/finder/scan/${todo[i].id}`, {});
        rows = rows.map((x) => (x.id === b.id ? b : x));
        if (b.email) found += 1;
      } catch (e) { /* the next one */ }
    }
    draw();
    say(`Read ${todo.length} websites, found ${found} email addresses.`);
  }));
  $("#f-campaign").addEventListener("click", () => {
    if (!chosen.size) { toast("Tick the businesses to email first."); return; }
    go("emails", { ids: [...chosen] });
  });
}

// ------------------------------------------------------------------ emails
const STATE = { writing: "AI is writing", ready: "Ready to send", sending: "Running" };

export async function emailsPage(el, start) {
  if (start && start.open) { await campaign(el, start.open); return; }
  const d = await api("/api/campaigns");
  const pct = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : "-");
  const tile = (v, label, cls = "") => `<div class="tile ${cls}"><b>${v}</b><span>${label}</span></div>`;
  el.innerHTML = head("Email automation", "The AI writes a personal email for each business, follows up on day 3 and day 7, stops when someone replies, and counts opened, clicked and replied. Every email has an unsubscribe link.")
    + `<p class="say ${d.mail.connected ? "good" : ""}" style="margin-bottom:14px">${d.mail.connected ? `Emails go out from ${esc(d.mail.address)} (${esc(d.mail.kind)}).`
      : 'No email account is connected, so emails are sample sends: nothing leaves the server. Connect your Gmail, Outlook or SMTP account in <a href="?page=settings">Settings</a>.'}</p>
    <div class="card" style="margin-bottom:14px"><h2>How it works</h2><ol class="steps">
      <li><b>Choose businesses.</b> In the Lead finder, tick the businesses and press "Email the chosen ones".</li>
      <li><b>The AI writes.</b> For each business it writes three emails: the first email, a follow-up for day 3 and a last one for day 7. It uses the business name, kind and area. You can read every email before anything is sent.</li>
      <li><b>You press Send.</b> The first email goes out from your own email address.</li>
      <li><b>Follow-ups go by themselves.</b> No answer after 3 days: the second email. No answer after 7 days: the last one.</li>
      <li><b>It stops by itself.</b> When a business replies or unsubscribes, it gets no more emails. Every email has an unsubscribe link.</li>
      <li><b>You see the results.</b> Who opened, who clicked, who replied.</li></ol></div>
    <div class="stack">${d.campaigns.map((c) => `<div class="card clickable" data-camp="${c.id}"><div class="row"><h2>${esc(c.name)}</h2>${sampleChip(c.sample)}
      <span class="chip ${c.status === "sending" ? "good" : "warm"}">${STATE[c.status] || esc(c.status)}</span><span class="grow"></span><span class="muted small">${esc(ago(c.at))}</span></div>
      <div class="grid tiles" style="margin-top:12px">${tile(c.businesses, "Businesses")}${tile(c.sent, "Emails sent")}${tile(c.opened, `Opened (${pct(c.opened, c.businesses)})`)}
      ${tile(c.clicked, `Clicked (${pct(c.clicked, c.businesses)})`)}${tile(c.replied, `Replied (${pct(c.replied, c.businesses)})`, "red")}${tile(c.unsubscribed, "Unsubscribed")}</div></div>`).join("")}</div>
    <p style="margin-top:14px"><button class="btn primary" id="e-new">New campaign: choose businesses</button></p>`;
  $$("[data-camp]", el).forEach((c) => c.addEventListener("click", () => campaign(el, c.dataset.camp).catch((e) => toast(e.message))));
  $("#e-new").addEventListener("click", () => go("finder"));
  if (start && start.ids) {
    const box = drawer(`<h2>New email campaign</h2><p class="muted" style="margin:6px 0 14px">${start.ids.length} businesses chosen. The AI writes a personal first email and two follow-ups for each one that has an email address. Nothing is sent until you press Send.</p>
      <label>Campaign name<input id="c-name" maxlength="120" placeholder="Rental companies, Dubai"></label><button class="btn primary wide" id="c-make" style="margin-top:14px">Write the emails</button>`);
    $("#c-make", box).addEventListener("click", (ev) => press(ev.target, async () => {
      const r = await api("/api/campaigns", { name: $("#c-name", box).value, ids: start.ids });
      closeDrawer();
      go("emails", { open: r.id });
    }));
  }
}

async function campaign(el, id) {
  const c = await api(`/api/campaigns/${id}`);
  const rows = c.businesses;
  const next = (b) => {
    if (["replied", "unsubscribed"].includes(b.status)) return "Stopped";
    const e = b.emails.find((x) => !x.sent);
    if (!e) return "All sent";
    return e.due ? `${e.label}: ${when(e.due)}` : e.label;
  };
  const seen = (b) => {
    const sent = b.emails.filter((e) => e.sent), last = sent.map((e) => e.opened).filter(Boolean).sort().pop();
    return last ? `<span class="chip good">Opened</span><br>${esc(ago(last))}` : sent.length ? '<span class="chip">Not opened</span>' : "";
  };
  const buttons = c.sample ? "" : `<button class="btn small" id="c-write" ${c.status === "writing" ? "disabled" : ""}>Write again</button>
    <button class="btn small primary" id="c-send" ${c.status === "ready" ? "" : "disabled"}>Send first emails</button>`;
  const note = c.status === "writing" ? `<p class="say" style="margin-bottom:12px">The AI is writing: ${esc(c.note)}. This page updates by itself.</p>`
    : c.note && !c.sample ? `<p class="say" style="margin-bottom:12px">${esc(c.note)}.</p>` : "";
  el.innerHTML = head(c.name, `${rows.length} businesses · ${c.sent} emails sent · ${c.opened} opened · ${c.clicked} clicked · ${c.replied} replied · ${c.unsubscribed} unsubscribed`,
    `<button class="btn small" id="c-back">All campaigns</button>${buttons}`) + note
    + `<div class="table-wrap"><table data-campaign="${esc(id)}"><tr><th>Business</th><th>Kind</th><th>Email</th><th>Status</th><th>Sent</th><th>Opened</th><th>Next</th><th></th></tr>${
      rows.map((b, i) => `<tr><td><b>${esc(b.name)}</b><br><span class="muted small">${esc(place(b))}</span></td><td>${esc(b.kind_name)}</td><td>${esc(b.email)}</td>
        <td>${statusChip(b.status)}${b.reply ? `<br><span class="small">"${esc(b.reply)}"</span>` : ""}</td><td>${b.emails.filter((e) => e.sent).length} of 3</td><td class="small">${seen(b)}</td>
        <td class="small">${esc(next(b))}</td><td><button class="btn small" data-view="${i}">View emails</button></td></tr>`).join("")}</table></div>`;
  $("#c-back").addEventListener("click", () => go("emails"));
  if ($("#c-write")) $("#c-write").addEventListener("click", (ev) => press(ev.target, async () => { await api(`/api/campaigns/${id}/write`, {}); await campaign(el, id); }));
  if ($("#c-send")) {
    $("#c-send").addEventListener("click", (ev) => press(ev.target, async () => {
      const r = await api(`/api/campaigns/${id}/send`, {});
      toast(`${r.sent} first emails sent (${r.real} real, ${r.sent - r.real} sample)${r.failed ? `, ${r.failed} failed` : ""}. Follow-ups go by themselves on day 3 and day 7.`);
      await campaign(el, id);
    }));
  }
  $$("[data-view]", el).forEach((b) => b.addEventListener("click", () => {
    const x = rows[b.dataset.view];
    const box = drawer(`<h2>${esc(x.name)}</h2><p class="muted">${esc(x.email)} · ${statusChip(x.status)}</p><div class="stack" style="margin-top:12px">
      ${x.emails.map((e) => `<div class="card"><div class="row"><span class="chip">${esc(e.label)}</span>
        ${e.sent ? `<span class="chip good">Sent ${esc(when(e.sent))}${e.real ? "" : " (sample)"}</span>` : '<span class="chip">Not sent yet</span>'}
        ${e.opened ? `<span class="chip good">Opened ${esc(when(e.opened))}</span>` : e.sent ? '<span class="chip">Not opened yet</span>' : ""}${e.clicked ? '<span class="chip warm">Clicked</span>' : ""}</div>
        <h3 style="margin-top:8px">${esc(e.subject || "Not written yet")}</h3><pre class="small" style="margin-top:6px">${esc(e.body)}</pre></div>`).join("")}
      <p class="muted small">Each email ends with a button, the company name and an unsubscribe link, added by the system.</p>
      ${["replied", "unsubscribed"].includes(x.status) ? "" : '<button class="btn" id="mark-reply">Mark as replied (stops the follow-ups)</button>'}</div>`);
    if ($("#mark-reply", box)) {
      $("#mark-reply", box).addEventListener("click", (ev) => press(ev.target, async () => { await api(`/api/businesses/${x.id}/reply`, {}); closeDrawer(); await campaign(el, id); }));
    }
  }));
  if (c.status === "writing") {
    setTimeout(() => { if ($(`table[data-campaign="${id}"]`)) campaign(el, id).catch(() => {}); }, 4000);
  }
}

// ------------------------------------------------------------------ follow-ups
export async function followupsPage(el) {
  const d = await api("/api/followups");
  const template = d.template ? "A WhatsApp template is set for messages after 24 hours."
    : "WhatsApp only allows free messages for 24 hours after the customer's last message. The second follow-up needs an approved template (not set yet).";
  el.innerHTML = head("Follow-ups and reminders", "Three things run by themselves, every few minutes, day and night.",
    '<button class="btn small" id="fu-run">Run follow-ups now</button><button class="btn small" id="fu-report">Send today\'s report now</button>')
    + `<div class="grid cols-3"><div class="card"><h2>WhatsApp follow-ups</h2>
        <p class="small" style="margin-top:6px">A lead who stops replying gets a friendly message after ${d.hours[0]} hours and a last one after ${d.hours[1]} hours. It stops as soon as they answer.</p>
        <p class="muted small" style="margin-top:6px">${template}</p></div>
      <div class="card"><h2>Test drive reminders</h2><p class="small" style="margin-top:6px">Everyone with a test drive in the next 24 hours gets one reminder with the car, the time and what to bring.</p></div>
      <div class="card"><h2>Daily report</h2><p class="small" style="margin-top:6px">Every day at ${d.report_hour}:00 Dubai time the owner gets the numbers of the day, the hot leads to call first and tomorrow's test drives.</p>
        <p class="muted small" style="margin-top:6px">Goes to: the app${d.owner_email ? ", the owner's email" : ""}${d.team ? ", the team's WhatsApp" : ""}.</p></div></div>
    <div class="grid cols-2" style="margin-top:14px"><div class="card"><h2>Test drives coming up</h2><div class="list">${d.drives.map((t) => `<div><div class="who"><b>${esc(t.name)}</b>
        <span class="muted small">${esc(t.car)} · ${esc(t.day_words)} ${esc(t.time)}</span></div>${sampleChip(t.sample)}
        <span class="chip ${t.reminded ? "good" : ""}">${t.reminded ? "Reminded" : "Reminder waiting"}</span></div>`).join("") || '<p class="muted">None booked.</p>'}</div></div>
      <div class="card"><h2>Sent by itself</h2><div class="list">${d.log.map((e) => `<div class="clickable" data-lead="${e.lead_id}"><div class="who"><b>${esc(e.name || "Lead")}</b>
        <span class="muted small">${esc(e.text)}</span></div><span class="muted small">${esc(ago(e.at))}</span></div>`).join("") || '<p class="muted">Nothing yet.</p>'}</div></div></div>
    <h2 style="margin:20px 0 10px">Daily reports</h2><div class="stack">${d.reports.map((r) => `<div class="card"><p class="muted small">${esc(r.day)} · sent to: ${esc(r.sent_to)}</p>
      <pre style="margin-top:8px">${esc(r.text)}</pre></div>`).join("")}</div>`;
  $$("[data-lead]", el).forEach((b) => b.addEventListener("click", () => window.fcLead(b.dataset.lead)));
  $("#fu-run").addEventListener("click", (ev) => press(ev.target, async () => {
    const r = await api("/api/followups/run", {});
    toast(`${r.followups} follow-ups and ${r.reminders} reminders sent.`);
    go("followups");
  }));
  $("#fu-report").addEventListener("click", (ev) => press(ev.target, async () => {
    const r = await api("/api/report/run", {});
    toast(`Report made (${r.sent_to}).`);
    go("followups");
  }));
}

// ------------------------------------------------------------------ settings
const OFF = 'aria-disabled="true" style="opacity:.5;pointer-events:none"';
const SOURCE = { osm: "OpenStreetMap", tomtom: "TomTom", geoapify: "Geoapify" };

export async function settingsPage(el) {
  const d = await api("/api/settings");
  const m = d.mail;
  const connect = `<div class="row"><a class="btn" ${d.gmail_ready ? 'href="/oauth/gmail/start"' : OFF}>Sign in with Gmail</a>
      <a class="btn" ${d.outlook_ready ? 'href="/oauth/outlook/start"' : OFF}>Sign in with Outlook</a></div>
    ${d.gmail_ready && d.outlook_ready ? "" : '<p class="muted small" style="margin-top:8px">A greyed sign-in button needs its sign-in app set up on the server first. SMTP below works without it.</p>'}
    <h3 style="margin:16px 0 8px">Or SMTP with an app password</h3>
    <form id="smtp" class="form"><label>SMTP server<input name="host" required placeholder="smtp.gmail.com"></label><label>Port<select name="port"><option>465</option><option>587</option></select></label>
      <label>Your email address<input name="user" type="email" required autocomplete="off"></label><label>App password<input name="password" type="password" required autocomplete="new-password"></label>
      <label>IMAP server (to see replies)<input name="imap" placeholder="imap.gmail.com"></label><button class="btn primary">Connect</button></form>
    <p class="muted small" style="margin-top:8px">Use an app password, not your normal password. It is kept encrypted and is never shown again.</p>`;
  const groups = [...new Set(d.keys.map((k) => k.group))];
  const keyRows = groups.map((g) => `<h3 style="margin:14px 0 4px">${esc(g)}</h3>${g === "WhatsApp" ? `<p class="muted small">In Meta's webhook form use this address: ${esc(d.webhook)}</p>` : ""}
    ${d.keys.filter((k) => k.group === g).map((k) => `<form class="conn key-form" data-key="${esc(k.name)}"><div class="who"><b>${esc(k.label)}</b><span>${esc(k.hint)}</span></div>
      <span class="chip ${k.set ? "good" : ""}">${k.set ? "Saved" : "Not set"}</span>
      <input type="password" autocomplete="off" placeholder="${k.set ? "Paste a new one to change" : "Paste here"}" aria-label="${esc(k.label)}" style="width:210px;margin:0">
      <button class="btn small primary">Save</button>${k.here ? '<button type="button" class="btn small" data-clear>Take away</button>' : ""}</form>`).join("")}`).join("");
  el.innerHTML = head("Settings", "What is connected, and where you add your keys. A saved key is kept encrypted and is never shown again.")
    + `<div class="card"><h2>Connections</h2>${d.items.map((x) => `<div class="conn"><div class="who"><b>${esc(x.name)}</b><span>${esc(x.what)}</span></div>
      <span class="chip ${x.on ? "good" : ""}">${x.on ? "Connected" : "Not connected"}</span></div>`).join("")}</div>
    <div class="card"><h2>Add your keys</h2><p class="muted small" style="margin-top:4px">Paste a key and press Save. It works at once, no restart needed.</p>${keyRows}</div>
    <div class="card"><h2>Your email account</h2><p class="muted small" style="margin:4px 0 12px">Emails to businesses go out from your own address, and replies come to your own inbox.</p>
      ${m.connected ? `<p class="say good">Connected: ${esc(m.address)} (${esc(m.kind)}).</p><p style="margin-top:12px"><button class="btn" id="mail-off">Disconnect</button></p>` : connect}</div>
    <div class="card"><h2>Free map limits today</h2>${Object.entries(d.usage).map(([k, u]) => `<p class="small">${esc(SOURCE[k])}: ${num(u.used)} of ${num(u.limit)} used</p>`).join("")}</div>
    <div class="card"><h2>Sample data</h2><p class="small" style="margin:4px 0 12px">The sample leads, calls and chats are made fresh every day. Your own test leads and chats are kept.</p>
      <button class="btn" id="samples">Make the sample data fresh now</button></div>`;
  if ($("#mail-off")) $("#mail-off").addEventListener("click", (ev) => press(ev.target, async () => { await api("/api/settings/mail/disconnect", {}); go("settings"); }));
  if ($("#smtp")) {
    $("#smtp").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const f = Object.fromEntries(new FormData(ev.target));
      press(ev.target.querySelector("button"), async () => {
        await api("/api/settings/smtp", { ...f, port: Number(f.port) });
        toast("Email account connected.");
        go("settings");
      });
    });
  }
  $$(".key-form", el).forEach((f) => {
    const send = (value) => api("/api/settings/key", { name: f.dataset.key, value }).then(() => { toast(value ? "Saved." : "Taken away."); go("settings"); }).catch((e) => toast(e.message));
    f.addEventListener("submit", (ev) => { ev.preventDefault(); const v = f.querySelector("input").value.trim(); if (v) send(v); else toast("Paste the key first."); });
    const clear = f.querySelector("[data-clear]");
    if (clear) clear.addEventListener("click", () => send(""));
  });
  $("#samples").addEventListener("click", (ev) => press(ev.target, async () => { await api("/api/settings/samples", {}); toast("Sample data is fresh."); }));
}
