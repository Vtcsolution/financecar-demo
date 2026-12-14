// AI calls: talk to the AI in the browser, "Call this lead", and every call with recording, transcript, summary and score.
import { $, $$, api, esc, toast, when, heatChip, sampleChip, head, state } from "./core.js";

const RETELL_SDK = "https://cdn.jsdelivr.net/npm/retell-client-js-sdk@3.0.4/+esm";
const WHY = { off: "The voice agent is not connected yet (the server needs its voice keys, then: python -m app.voice).", limit: "Today's demo calls are used. Try again tomorrow." };
let call = null, wasLive = false, clockTimer = null, endTimer = null;

function say(text, bad) { const el = $("#call-say"); if (!el) return; el.textContent = text; el.hidden = !text; el.className = `say${bad ? " bad" : ""}`; }

function over(reload) {
  clearInterval(clockTimer); clearTimeout(endTimer);
  call = null;
  if ($("#call-live")) $("#call-live").hidden = true;
  $$(".call-btn").forEach((b) => { b.disabled = false; });
  if (!wasLive) { if ($("#call-say") && !$("#call-say").classList.contains("bad")) say("The call could not start. Check the microphone and try again.", true); return; }
  wasLive = false;
  say("Call ended. The recording, transcript, summary and score appear below in a few seconds.");
  let tries = 0;   // the summary is written after the call: look for it for a minute
  const again = setInterval(async () => {
    let done = false;
    try { done = await reload(); } catch (e) { done = true; }
    if (++tries >= 12 || done) clearInterval(again);
  }, 5000);
}

async function browserCall(c, title, reload) {
  wasLive = false;
  $$(".call-btn").forEach((b) => { b.disabled = true; });
  say("Connecting... allow the microphone if your browser asks.");
  try {
    const { RetellClient } = await import(RETELL_SDK);
    const client = new RetellClient({ key: c.public_key });
    call = client.createWebCall({
      agent_id: c.agent_id, retell_llm_dynamic_variables: c.variables, metadata: c.metadata, transcript: true,
      hooks: {
        onStatus: (s) => {
          if (s !== "live") return;
          wasLive = true; say("");
          $("#call-title").textContent = title; $("#call-words").innerHTML = ""; $("#call-live").hidden = false;
          const began = Date.now();
          clockTimer = setInterval(() => {
            const t = Math.floor((Date.now() - began) / 1000);
            if ($("#call-clock")) $("#call-clock").textContent = `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
          }, 1000);
        },
        onTranscript: (rows) => {
          const box = $("#call-words");
          if (!box) return;
          box.innerHTML = (rows || []).filter((t) => t.content).map((t) => `<p><b>${t.role === "agent" ? esc(state.me.agent) : "You"}:</b> ${esc(t.content)}</p>`).join("");
          box.scrollTop = box.scrollHeight;
        },
        onError: (e) => say((e && e.message) || "The call could not start. Check the microphone and try again.", true),
        onEnd: () => over(reload),
      },
    });
    endTimer = setTimeout(() => { if (call) call.end().catch(() => over(reload)); }, (c.max_seconds + 5) * 1000);
  } catch (e) { say("The call could not start. Check the microphone and try again.", true); over(reload); }
}

function row(c) {
  const time = `${Math.floor(c.seconds / 60)}:${String(c.seconds % 60).padStart(2, "0")}`;
  return `<div class="card"><div class="row"><h3>${esc(c.name || c.phone || "Unknown caller")}</h3>${sampleChip(c.sample)}
    <span class="chip">${c.direction === "outbound" ? "AI called the lead" : "Lead called, AI answered"}</span><span class="chip">${c.mode === "browser" ? "Browser" : "Phone"}</span>
    ${heatChip(c.heat)}${c.booked ? '<span class="chip good">Test drive booked</span>' : ""}<span class="grow"></span><span class="muted small">${esc(when(c.at))} · ${time}</span></div>
    ${c.status !== "done" ? '<p class="muted small" style="margin-top:8px">The AI is writing the summary...</p>' : `<p style="margin-top:8px">${esc(c.summary)}</p>`}
    ${c.reason ? `<p class="muted small">Score reason: ${esc(c.reason)}</p>` : ""}
    ${c.recording ? `<audio controls preload="none" src="${esc(c.recording)}"></audio>`
    : `<p class="muted small" style="margin-top:6px">${c.sample ? "Sample call: no recording. A real call has its recording here." : "Recording not ready yet."}</p>`}
    ${c.transcript ? `<details style="margin-top:8px"><summary class="small" style="cursor:pointer;font-weight:700">Transcript</summary><pre class="small" style="margin-top:8px">${esc(c.transcript)}</pre></details>` : ""}</div>`;
}

export async function callsPage(el, lead) {
  const d = await api("/api/calls");
  const leads = (await api("/api/leads")).leads;
  el.innerHTML = head("AI calls", "The AI answers the business number 24/7 and calls new leads. Every call is recorded, written down, summarised and scored hot, warm or cold.")
    + `<div class="grid cols-2"><div class="card"><h2>Call the showroom</h2>
        <p class="muted small" style="margin:4px 0 12px">You are the customer. The AI answers, like it would on the business number.${d.phone_on ? ` Or call ${esc(d.number)} from any phone.` : ""}</p>
        <button class="btn primary call-btn" id="call-in">Talk to the AI in your browser</button></div>
      <div class="card"><h2>Call this lead</h2><p class="muted small" style="margin:4px 0 12px">The AI calls a lead about their car. In the demo the call plays in your browser and you answer as the lead.</p>
        <div class="form"><label>Lead<select id="call-lead">${leads.map((x) => `<option value="${x.id}"${lead && lead.id === x.id ? " selected" : ""}>${esc(x.name || "No name")} · ${esc(x.car || x.kind)}</option>`).join("")}</select></label>
        <button class="btn primary call-btn" id="call-out">Call this lead</button>${d.phone_on ? '<button class="btn call-btn" id="call-phone">Call their real phone</button>' : ""}</div></div></div>
    <p id="call-say" class="say" style="margin-top:12px" hidden></p>
    <div id="call-live" class="call-live" style="margin-top:12px" hidden><div class="row"><h3 id="call-title"></h3><span class="chip bad">Live</span><span id="call-clock" class="muted">0:00</span><span class="grow"></span>
      <button class="btn primary small" id="call-end">End call</button></div><div id="call-words" class="words"></div><p class="muted small">Demo calls end by themselves after four minutes.</p></div>
    <h2 style="margin:20px 0 10px">Calls</h2><div id="call-list" class="stack"></div>`;
  const draw = (rows) => { if ($("#call-list")) $("#call-list").innerHTML = rows.map(row).join("") || '<p class="muted">No calls yet.</p>'; };
  const reload = async () => { const r = await api("/api/calls"); draw(r.calls); return Boolean(r.calls[0] && !r.calls[0].sample && r.calls[0].status === "done"); };
  draw(d.calls);
  const begin = async (body, title) => {
    try {
      const c = await api("/api/voice/start", body);
      if (!c.ok) { say(WHY[c.reason] || "The call could not start.", true); return; }
      if (c.mode === "phone") { say("The AI is calling their phone now. The call appears below when it ends."); setTimeout(() => reload().catch(() => {}), 60000); return; }
      await browserCall(c, title, reload);
    } catch (e) { say(e.message, true); }
  };
  const chosen = () => leads.find((x) => String(x.id) === $("#call-lead").value);
  $("#call-in").addEventListener("click", () => begin({}, "You called the showroom"));
  $("#call-out").addEventListener("click", () => { const x = chosen(); if (x) begin({ lead_id: x.id }, `The AI is calling ${x.name || "the lead"} (you answer as the lead)`); });
  if ($("#call-phone")) {
    $("#call-phone").addEventListener("click", () => {
      const x = chosen();
      if (x && window.confirm(`Call ${x.name} on ${x.phone} now? This is a real phone call.`)) begin({ lead_id: x.id, phone: true }, "");
    });
  }
  $("#call-end").addEventListener("click", () => { if (call) call.end().catch(() => over(reload)); });
  if (lead) { toast(`Ready to call ${lead.name || "this lead"}: press Call this lead.`); $("#call-out").scrollIntoView({ block: "center" }); }
}
