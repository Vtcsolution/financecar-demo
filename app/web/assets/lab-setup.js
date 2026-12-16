// The set-up guide and the test checklist. The guide's words come from the server (app/lab_guide.py), the same words as the PDF.
const $ = sel => document.querySelector(sel);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = n => '$' + (Number(n) || 0).toFixed(n < 1 ? 3 : 2);
const get = async path => (await fetch('/lab/api/' + path)).json();
const post = (path, body) => fetch('/lab/api/' + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

const LINES = [['key', 'Key works'], ['english', 'English call completed'], ['arabic', 'Arabic call completed'], ['interrupt', 'Interrupting the agent works (it stops and listens)'],
  ['rated', 'Rated "sounds human" from 1 to 5'], ['cost', 'Cost per minute noted']];
const BY_HAND = ['interrupt', 'cost'];

function guide(G) {
  $('#safety').textContent = G.safety;
  $('#checked').textContent = `Links, menu names and prices were checked against each provider's own pages on ${G.checked}. Providers change their menus; if a name is different, look for "API Keys" in the settings.`;
  $('#steps').innerHTML = G.providers.map((p, i) => `
    <article class="step" id="p-${esc(p.id)}">
      <div class="row"><span class="num">${i + 1}</span><h2 class="grow">${esc(p.name)}</h2>${p.optional ? '<span class="pill missing">Optional</span>' : '<span class="pill ready">Test this one</span>'}</div>
      <p><b>What it is:</b> ${esc(p.what)}</p>
      <p><b>Why we test it:</b> ${esc(p.why)}</p>
      <p><b>Sign up:</b> <a href="${esc(p.signup)}" target="_blank" rel="noopener noreferrer">${esc(p.signup)}</a></p>
      <h3>Create the key</h3>
      <ol>${p.steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>
      <p><b>Card or credit:</b> ${esc(p.money)}</p>
      <p><b>Where to paste it:</b> ${p.env.map(e => `<code>${esc(e)}=</code>`).join(' and ')} in the .env file.${p.env_note ? ' ' + esc(p.env_note) : ''}</p>
      <p class="safety">${esc(p.safety || G.safety)}</p>
    </article>`).join('');
}

function list(S) {
  const cell = (p, key) => {
    const on = !!p.list[key];
    if (BY_HAND.includes(key)) return `<td><label class="tick"><input type="checkbox" data-p="${esc(p.id)}" data-i="${key}" ${on ? 'checked' : ''}><span>${on ? 'Done' : 'Tick when done'}</span></label></td>`;
    return `<td><span class="state ${on ? 'yes' : 'no'}">${on ? 'Done' : 'Not yet'}</span></td>`;
  };
  $('#list').innerHTML = `<tr><th>Provider</th>${LINES.map(l => `<th>${esc(l[1])}</th>`).join('')}</tr>`
    + S.providers.map(p => `<tr><td><b>${esc(p.name)}</b><br><span class="small muted">${money(p.price)} a minute</span></td>${LINES.map(l => cell(p, l[0])).join('')}</tr>`).join('');
  document.querySelectorAll('#list input').forEach(box => {
    box.onchange = async () => { await post('tick', { provider: box.dataset.p, item: box.dataset.i, done: box.checked }); load(); };
  });

  const avg = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
  const sums = S.providers.map(p => ({ p, n: S.results.filter(r => r.provider === p.id).length, rating: avg(S.results.filter(r => r.provider === p.id && r.rating).map(r => r.rating)) })).filter(x => x.n);
  const rated = sums.filter(x => x.rating !== null);
  const q = rated.length ? rated.reduce((a, b) => (b.rating > a.rating ? b : a)) : null;
  const c = sums.length ? sums.reduce((a, b) => (b.p.price < a.p.price ? b : a)) : null;
  $('#best').innerHTML = sums.length
    ? `<p><b>Best for quality:</b> ${q ? `${esc(q.p.name)}, ${q.rating.toFixed(1)} out of 5 for "sounds human"` : 'rate a call from 1 to 5 to see it'}.</p>
       <p><b>Best for price:</b> ${esc(c.p.name)}, about ${money(c.p.price)} a minute.</p>
       <p class="small muted">From the test calls saved so far. The full comparison table is in the test lab.</p>`
    : '<p class="muted">The best provider for quality and for price shows here after the first test calls.</p>';
}

async function load() { list(await get('state')); }

guide(await get('guide'));
load();
