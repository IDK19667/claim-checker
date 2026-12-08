import { courseGrade, letter, neededOnFinal, gpa } from './grade.js';
const $ = s => document.querySelector(s), esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
let K = new URLSearchParams(location.search).get('k') || ls.get('k');
if (!K) K = prompt('Access key') || '';
ls.set('k', K); if (location.search) history.replaceState(null, '', '/');
const H = { 'x-k': K };
let D = null, cur = null, over = {}, extra = [];
const lv = JSON.parse(ls.get('lv') || '{}');

async function load() {
  try { const r = await fetch('/api/data', { headers: H }); if (r.ok) { D = await r.json(); ls.set('d', JSON.stringify(D)); } else if (r.status === 401) $('#st').textContent = 'Wrong access key. Open the app link with ?k=KEY'; }
  catch {}
  D = D || JSON.parse(ls.get('d') || 'null');
  render();
}
const cats = c => c.cats, pctOf = c => courseGrade(c.cats, c.asg) ?? c.pct;
const f = p => p == null ? '--' : p.toFixed(2) + '% ' + letter(p);

function render() {
  if (!D?.snap) { $('#st').textContent = 'No data yet. Press Sync now.'; return; }
  const s = D.status, cs = D.snap.courses;
  $('#st').textContent = (s && !s.ok ? 'LAST SYNC FAILED: ' + s.error + '. Showing older data. ' : '') + 'Data from ' + new Date(D.snap.t).toLocaleString();
  $('#cl').innerHTML = cs.map(c => `<div class="r"><span>${esc(c.name)}</span><b>${f(pctOf(c))}</b></div>`).join('');
  $('#gpa').innerHTML = gpaUI(cs);
  const old = $('#sel').value; $('#sel').innerHTML = cs.map(c => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('');
  if (old) $('#sel').value = old; pick(); graph();
}
function gpaUI(cs) {
  const row = c => `<div class="r"><span>${esc(c.name)}</span><select data-lv="${esc(c.id)}">${['reg', 'honors', 'ap'].map(l => `<option ${lv[c.id] === l ? 'selected' : ''} value="${l}">${l}</option>`).join('')}</select></div>`;
  const g = lvl => gpa(cs.map(c => ({ pct: pctOf(c), level: lvl ?? (lv[c.id] || "reg") })));
  const n = x => x == null ? '--' : x.toFixed(2);
  return `<div>Unweighted: <b>${n(g('reg'))}</b> &nbsp; With your honors/AP picks: <b>${n(g())}</b></div>` + cs.map(row).join('');
}
$('#gpa').addEventListener('change', e => { const id = e.target.dataset.lv; if (id) { lv[id] = e.target.value; ls.set('lv', JSON.stringify(lv)); $('#gpa').innerHTML = gpaUI(D.snap.courses); } });

function pick() {
  cur = D.snap.courses.find(c => String(c.id) === $('#sel').value) || D.snap.courses[0]; over = {}; extra = []; detail();
}
function merged() {
  return cur.asg.map(a => (a.id in over ? { ...a, score: over[a.id] } : a)).concat(extra);
}
function detail() {
  const a = merged(), p = courseGrade(cur.cats, a);
  $('#dt').innerHTML = `<div class="r"><b>Result</b><b>${f(p ?? cur.pct)}</b></div>` +
    (cur.cats.length ? `<div class="m">${cur.cats.map(c => esc(c.name) + ' ' + c.weight + '%').join(' · ')}</div>` : '') +
    `<table>${cur.asg.map(x => `<tr><td>${esc(x.name)}<br><span class="m">${esc(x.cat)}${x.extra ? ' · extra credit' : ''}${x.dropped ? ' · dropped' : ''}</span></td>
      <td><input data-a="${esc(x.id)}" inputmode="decimal" value="${x.id in over ? over[x.id] ?? '' : x.score ?? ''}"> / ${x.total ?? '?'}</td></tr>`).join('')}</table>
    <div class="r"><span>Pretend assignment:</span><span><select id="xc">${cur.cats.map(c => `<option>${esc(c.name)}</option>`).join('')}</select>
    <input id="xs" placeholder="score"> / <input id="xt" placeholder="total"> <button id="xa">Add</button></span></div>
    <button id="xr">Reset what-if</button>`;
  fin(p ?? cur.pct);
}
$('#sel').onchange = pick;
$('#dt').addEventListener('input', e => { const id = e.target.dataset.a; if (id == null) return; const key = cur.asg.find(a => String(a.id) === id).id; over[key] = e.target.value === '' ? null : +e.target.value; refresh(); });
$('#dt').addEventListener('click', e => {
  if (e.target.id === 'xr') { over = {}; extra = []; detail(); }
  if (e.target.id === 'xa') { extra.push({ id: 'x' + extra.length, cat: $('#xc').value, score: +$('#xs').value, total: +$('#xt').value }); detail(); }
});
function refresh() { const p = courseGrade(cur.cats, merged()); $('#dt .r b:last-child').textContent = f(p ?? cur.pct); fin(p ?? cur.pct); }

function fin(p) {
  $('#fin').innerHTML = `<div class="m">Uses the what-if grade above (${f(p)}).</div>
    Final worth <input id="fw" value="20">% &nbsp; Target <select id="ft"><option>90</option><option>80</option><option>70</option><option>60</option></select>%
    &nbsp; Max score <input id="fm" value="100"><div id="fo" style="margin-top:8px"></div>`;
  const go = () => { const r = neededOnFinal(p, +$('#fw').value, +$('#ft').value, +$('#fm').value || 100); $('#fo').innerHTML = `<b>${esc(r.msg)}</b>`; };
  $('#fin').oninput = go; go();
}

function graph() {
  const h = D.hist || [], id = $('#sel').value, pts = h.filter(x => x.g[id] != null).map(x => [x.t, x.g[id]]);
  if (pts.length < 2) { $('#gr').innerHTML = '<span class="m">Needs at least 2 changes to draw. Selected class: ' + esc(cur?.name) + '</span>'; return; }
  const t0 = pts[0][0], t1 = pts.at(-1)[0], lo = Math.min(...pts.map(p => p[1])) - 1, hi = Math.max(...pts.map(p => p[1])) + 1;
  const xy = p => `${(p[0] - t0) / (t1 - t0 || 1) * 300},${100 - (p[1] - lo) / (hi - lo) * 100}`;
  $('#gr').innerHTML = `<svg viewBox="-2 -2 304 104" width="100%"><polyline fill="none" stroke="#eee" stroke-width="2" points="${pts.map(xy).join(' ')}"/></svg>
    <div class="m">${esc(cur?.name)}: ${lo.toFixed(1)}% to ${hi.toFixed(1)}%</div>`;
}
$('#sel').addEventListener('change', graph);

$('#sync').onclick = async () => { $('#st').textContent = 'Syncing…'; try { await fetch('/api/sync', { method: 'POST', headers: H }); } catch {} load(); };
$('#pn').onclick = async () => {
  try {
    if (await Notification.requestPermission() !== 'granted') return alert('Notifications were blocked.');
    const reg = await navigator.serviceWorker.ready, { key } = await (await fetch('/api/vapid', { headers: H })).json();
    const u8 = Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: u8 });
    await fetch('/api/subscribe', { method: 'POST', headers: H, body: JSON.stringify(sub.toJSON()) });
    await fetch('/api/test-push', { method: 'POST', headers: H }); alert('Enabled. A test notification is on its way.');
  } catch (e) { alert('Could not enable notifications: ' + e.message); }
};
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
load();
