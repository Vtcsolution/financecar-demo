// Finance Car AI Call Agent Test Lab: the page. One call at a time; each provider has its own small adapter in lab-providers.js.
import { adapters } from './lab-providers.js';

const $ = (sel, el = document) => el.querySelector(sel);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = n => '$' + (Number(n) || 0).toFixed(n < 1 ? 3 : 2);
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const ICON = {
  call: '<svg viewBox="0 0 24 24"><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/></svg>',
  end: '<svg viewBox="0 0 24 24"><path d="M3 15c5-5 13-5 18 0l-2.5 2.5-3-1.5v-3a10 10 0 0 0-7 0v3l-3 1.5z"/></svg>',
};

let S = null;        // what the server says: providers, prices, results
let live = null;     // the call going on now

async function api(path, body, method) {
  const r = await fetch('/lab/api/' + path, { method: method || (body ? 'POST' : 'GET'), headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || 'That did not work. Try again.');
  return data;
}

function alertBox(text) {
  const el = $('#alert');
  el.textContent = text || '';
  el.hidden = !text;
}

// ---------------------------------------------------------------- the cards

function meterHtml(p) {
  const left = p.price > 0 && p.credit > 0 ? Math.max(0, (p.credit - p.used.cost) / p.price) : null;
  return `<div><b data-k="timer">0:00</b><span>this call</span></div>
    <div><b data-k="cost">$0.000</b><span>cost of this call (estimate)</span></div>
    <div><b data-k="left">${left === null ? 'n/a' : left.toFixed(0) + ' min'}</b><span>minutes left from credit</span></div>`;
}

function checkHtml(c) {
  if (!c) return '<span class="muted small">Not checked yet.</span>';
  const kind = c.state === 'ok' ? 'good' : c.state === 'unknown' ? 'warn' : 'bad';
  return `<span class="check ${kind}"><b>${esc(c.title)}</b>${c.fix ? ` ${esc(c.fix)}` : ''}</span>`;
}

async function checkKey(id) {
  const out = part(id, 'checked');
  out.innerHTML = '<span class="muted small">Checking...</span>';
  try {
    out.innerHTML = checkHtml(await api('check/' + id, {}));
  } catch (e) { out.innerHTML = `<span class="check bad">${esc(e.message)}</span>`; }
}

function card(p) {
  const el = document.createElement('article');
  el.className = 'card' + (p.ready ? '' : ' off');
  el.dataset.id = p.id;
  el.innerHTML = `
    <div class="row"><h2 class="grow">${esc(p.name)}</h2><span class="pill ${p.ready ? 'ready' : 'missing'}" data-k="status">${p.ready ? 'Ready' : 'Missing key'}</span></div>
    <p class="stack">${esc(p.stack)}</p>
    <button class="btn call" type="button" data-k="call" ${p.ready ? '' : 'disabled'}>${ICON.call}<span>${p.ready ? 'Start call' : 'Add key to enable'}</span></button>
    ${p.ready ? '' : `<p class="small muted">Add ${esc(p.missing.join(' and '))} to the .env file on the server, then restart the demo.</p>`}
    <div class="keycheck"><button class="btn plain" type="button" data-k="check" ${p.ready ? '' : 'disabled'}>Check key</button><span data-k="checked">${checkHtml(p.check)}</span></div>
    <div class="mic"><span class="bars" data-k="bars"><i></i><i></i><i></i><i></i><i></i></span><span data-k="who">Microphone off</span></div>
    <div class="meter" data-k="meter">${meterHtml(p)}</div>
    <div class="credit">
      <label for="credit-${p.id}">Starting credit ($)</label>
      <input id="credit-${p.id}" type="number" min="0" step="0.5" value="${p.credit || ''}" placeholder="0" data-k="credit">
      <button class="btn plain" type="button" data-k="save">Save</button>
      <span data-k="used">${p.used.minutes.toFixed(1)} min used, ${money(p.used.cost)} spent, ${money(p.price)} a minute</span>
    </div>
    <div class="talk" data-k="talk" aria-live="polite"><p class="note">The words of the call show here.</p></div>
    <div class="after" data-k="after" hidden></div>`;
  $('[data-k="call"]', el).onclick = () => (live && live.id === p.id ? endCall('you') : startCall(p.id));
  $('[data-k="check"]', el).onclick = () => checkKey(p.id);
  $('[data-k="save"]', el).onclick = async () => {
    try {
      await api('credit', { provider: p.id, dollars: Number($('[data-k="credit"]', el).value) || 0 });
      await load(true);
    } catch (e) { alertBox(e.message); }
  };
  return el;
}

const cardOf = id => $(`.card[data-id="${id}"]`);
const part = (id, k) => $(`[data-k="${k}"]`, cardOf(id));

function refreshCard(p) {
  if (live && live.id === p.id) return;
  part(p.id, 'meter').innerHTML = meterHtml(p);
  part(p.id, 'used').textContent = `${p.used.minutes.toFixed(1)} min used, ${money(p.used.cost)} spent, ${money(p.price)} a minute`;
}

// ---------------------------------------------------------------- the microphone light (also times how fast the agent answers)

async function micMeter(id) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const node = ctx.createAnalyser();
  node.fftSize = 512;
  ctx.createMediaStreamSource(stream).connect(node);
  const buf = new Uint8Array(node.fftSize);
  const bars = [...part(id, 'bars').children];
  let raf = 0;
  const tick = () => {
    node.getByteTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) sum += (v - 128) * (v - 128);
    const level = Math.min(1, Math.sqrt(sum / buf.length) / 40);
    bars.forEach((b, i) => { b.style.height = `${4 + Math.max(0, level * 18 * (1 - Math.abs(i - 2) * 0.22))}px`; });
    part(id, 'bars').classList.toggle('on', level > 0.12);
    // the caller is talking: remember when their voice was last heard (only while the agent is silent, so echo does not count)
    if (live && level > 0.12 && !live.agentTalking) { live.lastVoice = performance.now(); live.userSpoke = true; }
    raf = requestAnimationFrame(tick);
  };
  tick();
  return () => { cancelAnimationFrame(raf); stream.getTracks().forEach(t => t.stop()); ctx.close().catch(() => {}); bars.forEach(b => { b.style.height = ''; }); part(id, 'bars').classList.remove('on'); };
}

// ---------------------------------------------------------------- one call

function say(id, role, text, final, key) {
  if (!live || live.id !== id || !String(text || '').trim()) return;
  const box = part(id, 'talk');
  const k = key || `${role}-open`;
  let line = live.lines.get(k);
  if (!line) {
    if (!live.lines.size) box.innerHTML = '';
    const el = document.createElement('p');
    el.className = role === 'agent' ? 'a' : 'u';
    el.innerHTML = `<b>${role === 'agent' ? esc(S.persona) : 'You'}:</b> <span dir="auto"></span>`;
    box.appendChild(el);
    line = { el, role, text: '' };
    live.lines.set(k, line);
    live.order.push(line);
  }
  line.text = String(text).trim();
  $('span', line.el).textContent = line.text;
  line.el.classList.toggle('soft', !final);
  if (final && !key) live.lines.delete(k);   // the next words of this speaker start a new line
  box.scrollTop = box.scrollHeight;
}

function agentTalking(id, on) {
  if (!live || live.id !== id || live.agentTalking === on) return;
  live.agentTalking = on;
  part(id, 'who').innerHTML = on ? `<span class="who">${esc(S.persona)} is speaking</span>` : '<span class="who">Listening to you</span>';
  if (on && live.userSpoke && live.lastVoice) {
    const ms = performance.now() - live.lastVoice;
    if (ms > 80 && ms < 8000) live.replies.push(ms);
    live.userSpoke = false;
  }
}

async function startCall(id) {
  if (live) return alertBox('One call at a time. End the call that is going on first.');
  if (!window.isSecureContext || !navigator.mediaDevices) return alertBox('The microphone only works on a secure address (https) or on localhost.');
  alertBox('');
  const p = S.providers.find(x => x.id === id);
  const el = cardOf(id);
  const button = part(id, 'call');
  button.disabled = true;
  $('span', button).textContent = 'Connecting';
  part(id, 'after').hidden = true;
  part(id, 'talk').innerHTML = '<p class="note">Connecting. Allow the microphone if the browser asks.</p>';
  const language = document.querySelector('input[name="lang"]:checked').value;
  live = { id, language, lines: new Map(), order: [], replies: [], started: 0, agentTalking: false, lastVoice: 0, userSpoke: false, ended: false, stopMic: null, handle: null, timer: 0 };
  const mine = live;
  try {
    mine.stopMic = await micMeter(id);
    const session = await api('session/' + id, { language });
    if (mine.ended) return;
    mine.handle = await adapters[id]({
      session,
      max: S.max_call_seconds,
      connected: () => {
        if (mine.started || mine.ended) return;
        mine.started = performance.now();
        el.classList.add('live');
        part(id, 'status').className = 'pill oncall';
        part(id, 'status').textContent = 'On the call';
        button.disabled = false;
        button.classList.add('end');
        button.innerHTML = `${ICON.end}<span>End call</span>`;
        part(id, 'who').innerHTML = '<span class="who">Connected</span>';
        mine.timer = setInterval(() => {
          const s = (performance.now() - mine.started) / 1000;
          part(id, 'timer').textContent = clock(s);
          part(id, 'cost').textContent = money(s / 60 * p.price);
          if (p.price > 0 && p.credit > 0) part(id, 'left').textContent = Math.max(0, (p.credit - p.used.cost - s / 60 * p.price) / p.price).toFixed(0) + ' min';
          if (s >= S.max_call_seconds) endCall('the longest call time was reached');
        }, 500);
      },
      transcript: (role, text, final, key) => say(id, role, text, final !== false, key),
      agentSpeaking: on => agentTalking(id, !!on),
      error: message => { if (!mine.ended) { alertBox(`${p.name}: ${message}`); endCall('an error'); } },
      ended: () => endCall('the call was closed'),
    });
    if (mine.ended && mine.handle) mine.handle.stop();
  } catch (e) {
    alertBox(`${p.name}: ${e.name === 'NotAllowedError' ? 'the microphone was not allowed. Allow it in the browser and try again.' : e.message || 'could not start the call.'}`);
    endCall('an error');
  }
}

async function endCall(why) {
  const c = live;
  if (!c || c.ended) return;
  c.ended = true;
  clearInterval(c.timer);
  try { if (c.handle) await c.handle.stop(); } catch { /* already closed */ }
  if (c.stopMic) c.stopMic();
  live = null;
  const p = S.providers.find(x => x.id === c.id);
  const el = cardOf(c.id);
  el.classList.remove('live');
  part(c.id, 'status').className = 'pill ready';
  part(c.id, 'status').textContent = 'Ready';
  const button = part(c.id, 'call');
  button.disabled = false;
  button.classList.remove('end');
  button.innerHTML = `${ICON.call}<span>Start call</span>`;
  part(c.id, 'who').textContent = 'Microphone off';
  const seconds = c.started ? Math.round((performance.now() - c.started) / 1000) : 0;
  if (seconds < 3) { await load(true); return; }
  const after = part(c.id, 'after');
  after.hidden = false;
  after.innerHTML = `<p class="muted">Call ended (${esc(why)}). Saving and scoring the lead...</p>`;
  const reply = c.replies.length ? Math.round(c.replies.reduce((a, b) => a + b, 0) / c.replies.length) : null;
  try {
    const row = await api('result', { provider: c.id, language: c.language, seconds, reply_ms: reply, transcript: c.order.filter(l => l.text).map(l => ({ role: l.role, text: l.text })) });
    showAfter(c.id, row, why);
  } catch (e) {
    after.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
  }
  await load(true);
}

function showAfter(id, row, why) {
  const after = part(id, 'after');
  const L = row.lead || {};
  const fact = (k, v) => (v ? `<dt>${k}</dt><dd dir="auto">${esc(v)}</dd>` : '');
  after.innerHTML = `
    <p class="small muted">Call ended (${esc(why)}): ${clock(row.seconds)}, about ${money(row.cost)}${row.reply_ms ? `, the agent answered in about ${(row.reply_ms / 1000).toFixed(1)} s` : ''}.</p>
    <div class="lead">${L.score
      ? `<p><span class="score ${esc(L.score)}">${esc(L.score)} lead, ${Number(L.percent) || 0}%</span>: <span dir="auto">${esc(L.reason)}</span></p>
         <p dir="auto">${esc(L.summary)}</p>
         <dl>${fact('Need', L.need)}${fact('Name', L.name)}${fact('Number', L.phone)}${fact('Car', L.car)}${fact('Budget', L.budget)}${fact('Follow up by', L.follow_up)}</dl>`
      : `<p class="muted">${esc(row.lead_note || 'No lead summary for this call.')}</p>`}</div>
    <div class="row"><span>Sounds human?</span><span class="stars">${[1, 2, 3, 4, 5].map(n => `<button type="button" data-n="${n}">${n}</button>`).join('')}</span><span class="small muted" data-k="rated">1 = robot, 5 = like a person</span></div>`;
  after.querySelectorAll('.stars button').forEach(b => {
    b.onclick = async () => {
      const n = Number(b.dataset.n);
      try {
        await api('rate', { id: row.id, stars: n });
        after.querySelectorAll('.stars button').forEach(x => x.classList.toggle('on', Number(x.dataset.n) <= n));
        $('[data-k="rated"]', after).textContent = 'Saved.';
        await load(true);
      } catch (e) { alertBox(e.message); }
    };
  });
}

// ---------------------------------------------------------------- the comparison table

function tables() {
  const name = id => (S.providers.find(p => p.id === id) || {}).name || id;
  const rows = [...S.results].reverse();
  $('#results').innerHTML = `<tr><th>When (UTC)</th><th>Provider</th><th>Language</th><th>Length</th><th>Cost</th><th>Reply time</th><th>Sounds human</th><th>Lead</th><th></th></tr>`
    + (rows.length ? rows.map(r => `<tr><td>${esc(r.at)}</td><td>${esc(name(r.provider))}</td><td>${r.language === 'ar' ? 'Arabic' : 'English'}</td><td>${clock(r.seconds)}</td><td>${money(r.cost)}</td>
        <td>${r.reply_ms ? (r.reply_ms / 1000).toFixed(1) + ' s' : 'n/a'}</td><td>${r.rating ? r.rating + ' / 5' : 'not rated'}</td>
        <td class="wrap" dir="auto">${r.lead && r.lead.score ? `${esc(r.lead.score)} ${Number(r.lead.percent) || 0}%: ${esc(r.lead.reason)}` : ''}</td>
        <td><button class="link" data-del="${r.id}" type="button">Remove</button></td></tr>`).join('') : '<tr><td colspan="9" class="muted">No test call yet.</td></tr>');
  $('#results').querySelectorAll('[data-del]').forEach(b => { b.onclick = async () => { await api('result/' + b.dataset.del, null, 'DELETE').catch(e => alertBox(e.message)); await load(true); }; });

  const avg = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
  const sums = S.providers.map(p => {
    const mine = S.results.filter(r => r.provider === p.id);
    return { p, n: mine.length, perMin: p.price, reply: avg(mine.filter(r => r.reply_ms).map(r => r.reply_ms)), rating: avg(mine.filter(r => r.rating).map(r => r.rating)), cost: mine.reduce((x, r) => x + r.cost, 0) };
  });
  const tested = sums.filter(s => s.n);
  const best = (key, low) => { const v = tested.map(s => s[key]).filter(x => x !== null && x > 0); return v.length ? (low ? Math.min(...v) : Math.max(...v)) : null; };
  const bReply = best('reply', true), bRating = best('rating', false), bPrice = best('perMin', true);
  const mark = (v, b, text) => (v !== null && b !== null && v === b && tested.length > 1 ? `<span class="best">${text}</span>` : text);
  const rated = tested.filter(x => x.rating !== null);
  const q = rated.length ? rated.reduce((a, b) => (b.rating > a.rating ? b : a)) : null;
  const c = tested.length ? tested.reduce((a, b) => (b.perMin < a.perMin ? b : a)) : null;
  $('#best').innerHTML = tested.length
    ? `<p><b>Best for quality:</b> ${q ? `${esc(q.p.name)}, ${q.rating.toFixed(1)} out of 5 for "sounds human"` : 'rate a call from 1 to 5 to see it'}.</p>
       <p><b>Best for price:</b> ${esc(c.p.name)}, about ${money(c.perMin)} a minute.</p>
       <p class="small muted">From ${S.results.length} saved test ${S.results.length === 1 ? 'call' : 'calls'} on ${tested.length} of ${S.providers.length} providers. Test every provider in both languages before you decide.</p>`
    : '<p class="muted">The best provider for quality and for price shows here after the first test calls.</p>';
  $('#averages').innerHTML = '<tr><th>Provider</th><th>Test calls</th><th>Price a minute</th><th>Spent</th><th>Reply time</th><th>Sounds human</th></tr>'
    + sums.map(s => `<tr><td>${esc(s.p.name)}</td><td>${s.n}</td><td>${s.n ? mark(s.perMin, bPrice, money(s.perMin)) : money(s.perMin)}</td><td>${money(s.cost)}</td>
        <td>${s.reply === null ? 'n/a' : mark(s.reply, bReply, (s.reply / 1000).toFixed(1) + ' s')}</td><td>${s.rating === null ? 'not rated' : mark(s.rating, bRating, s.rating.toFixed(1) + ' / 5')}</td></tr>`).join('');
}

$('#export').onclick = () => {
  const name = id => (S.providers.find(p => p.id === id) || {}).name || id;
  const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [['When (UTC)', 'Provider', 'Language', 'Seconds', 'Cost ($)', 'Reply time (ms)', 'Sounds human (1-5)', 'Lead', 'Percent', 'Reason'].map(q).join(',')]
    .concat(S.results.map(r => [r.at, name(r.provider), r.language === 'ar' ? 'Arabic' : 'English', r.seconds, r.cost, r.reply_ms || '', r.rating || '', (r.lead || {}).score || '', (r.lead || {}).percent ?? '', (r.lead || {}).reason || ''].map(q).join(',')));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + lines.join('\n')], { type: 'text/csv' }));
  a.download = 'finance-car-call-agent-tests.csv';
  a.click();
  URL.revokeObjectURL(a.href);
};

async function load(keepCards) {
  try {
    S = await api('state');
  } catch (e) { return alertBox(e.message); }
  $('#rules').textContent = `Each test call ends by itself after ${Math.round(S.max_call_seconds / 60)} minutes. Prices are estimates from each provider's public price list, checked on ${S.prices_checked || 'an unknown date'}; they can be changed in lab_config.json.`;
  if (!keepCards || !$('#cards').children.length) {
    $('#cards').innerHTML = '';
    S.providers.forEach(p => $('#cards').appendChild(card(p)));
  } else S.providers.forEach(refreshCard);
  tables();
}

$('#check-all').onclick = async () => {
  const button = $('#check-all');
  button.disabled = true;
  S.providers.forEach(p => { part(p.id, 'checked').innerHTML = '<span class="muted small">Checking...</span>'; });
  try {
    const all = await api('check', {});
    S.providers.forEach(p => { part(p.id, 'checked').innerHTML = checkHtml(all[p.id]); });
  } catch (e) { alertBox(e.message); }
  button.disabled = false;
};

window.addEventListener('beforeunload', () => { if (live && live.handle) live.handle.stop(); });
load(false);
