// Cloudflare Worker: serves the API, syncs Infinite Campus every 10 min, sends push.
const J = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { 'content-type': 'application/json' } });
const b64u = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const enc = s => b64u(new TextEncoder().encode(s));

async function icSession(env) {
  const base = env.IC_BASE_URL.replace(/\/+$/, '').replace(/\/campus.*$/, '');
  const jar = new Map();
  const ic = async (path, opts = {}) => {
    const r = await fetch(base + path, { redirect: 'manual', ...opts, headers: {
      'User-Agent': 'Mozilla/5.0 (Linux; Android 14) grade-tracker', Accept: 'application/json, */*',
      Cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; '), ...(opts.headers || {}) } });
    for (const c of r.headers.getSetCookie?.() || []) { const kv = c.split(';')[0], i = kv.indexOf('='); jar.set(kv.slice(0, i), kv.slice(i + 1)); }
    return r;
  };
  const r = await ic('/campus/verify.jsp?nonBrowser=true', { method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ username: env.IC_USERNAME, password: env.IC_PASSWORD, appName: env.IC_APP_NAME, portalLoginPage: 'students' }) });
  const t = await r.text();
  if (/captcha/i.test(t)) throw new Error('captcha');
  if (/password-error|invalid/i.test(t) && !/success/i.test(t)) throw new Error('login refused');
  const get = async p => { const x = await ic(p); if (x.status !== 200) throw new Error(p + ' ' + x.status); return x.json(); };
  return get;
}

async function fetchSnapshot(env) {
  const get = await icSession(env);
  const grades = await get('/campus/resources/portal/grades');
  const courses = [];
  for (const enr of grades) for (const term of enr.terms || []) for (const c of term.courses || []) {
    const t = (c.gradingTasks || []).find(g => (g.progressPercent ?? g.percent) != null) || {};
    const course = { id: c.sectionID, name: c.courseName, term: term.termName, pct: t.progressPercent ?? t.percent ?? null, letter: t.progressScore ?? t.score ?? '', cats: [], asg: [] };
    try {
      const d = await get(`/campus/resources/portal/grades/detail/${c.sectionID}`);
      for (const det of d.details || []) for (const cat of det.categories || []) {
        course.cats.push({ name: cat.name, weight: +cat.weight || 0 });
        for (const a of cat.assignments || []) course.asg.push({
          id: a.objectSectionID ?? a.assignmentID ?? a.assignmentName, cat: cat.name, name: a.assignmentName,
          score: a.scorePoints ?? a.score ?? null, total: a.totalPoints ?? a.pointsPossible ?? null,
          extra: !!(a.extraCredit || a.isExtraCredit), dropped: !!(a.dropped || a.isDropped), date: a.dueDate || a.scoreModifiedDate || null });
      }
    } catch (e) { course.err = String(e.message); }
    courses.push(course);
  }
  if (!courses.length) throw new Error('no courses returned');
  return { t: Date.now(), courses };
}

const key = (c, a) => `${c.id}|${a.id}|${a.score}`;
function newGrades(old, cur) {
  if (!old) return [];
  const seen = new Set(old.courses.flatMap(c => c.asg.map(a => key(c, a))));
  return cur.courses.flatMap(c => c.asg.filter(a => a.score != null && !seen.has(key(c, a))).map(a => ({ course: c.name, name: a.name, score: a.score, total: a.total })));
}

async function vapidHeaders(env, endpoint) {
  const k = await crypto.subtle.importKey('jwk', JSON.parse(env.VAPID_PRIVATE_JWK), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign']);
  const body = enc(JSON.stringify({ typ: 'JWT', alg: 'ES256' })) + '.' + enc(JSON.stringify({ aud: new URL(endpoint).origin, exp: Math.floor(Date.now() / 1000) + 43200, sub: 'mailto:' + (env.VAPID_EMAIL || 'me@example.com') }));
  const sig = await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, k, new TextEncoder().encode(body));
  return { Authorization: `vapid t=${body}.${b64u(sig)}, k=${env.VAPID_PUBLIC}`, TTL: '86400' };
}

async function push(env) {
  const subs = JSON.parse((await env.KV.get('subs')) || '[]'), keep = [];
  for (const s of subs) {
    try {
      const r = await fetch(s.endpoint, { method: 'POST', headers: await vapidHeaders(env, s.endpoint) });
      if (r.status !== 404 && r.status !== 410) keep.push(s);
    } catch { keep.push(s); }
  }
  if (keep.length !== subs.length) await env.KV.put('subs', JSON.stringify(keep));
}

async function sync(env) {
  try {
    const snap = await fetchSnapshot(env);
    const old = JSON.parse((await env.KV.get('snap')) || 'null');
    const fresh = newGrades(old, snap);
    const hist = JSON.parse((await env.KV.get('hist')) || '[]');
    const row = Object.fromEntries(snap.courses.filter(c => c.pct != null).map(c => [c.id, c.pct]));
    const last = hist[hist.length - 1];
    if (!last || JSON.stringify(last.g) !== JSON.stringify(row)) hist.push({ t: snap.t, g: row });
    await env.KV.put('hist', JSON.stringify(hist.slice(-1000)));
    await env.KV.put('snap', JSON.stringify(snap));
    await env.KV.put('status', JSON.stringify({ t: snap.t, ok: true }));
    if (fresh.length) await push(env);
    return { ok: true, fresh };
  } catch (e) {
    await env.KV.put('status', JSON.stringify({ t: Date.now(), ok: false, error: String(e.message) }));
    return { ok: false, error: String(e.message) };
  }
}

export default {
  scheduled: (_e, env, ctx) => ctx.waitUntil(sync(env)),
  async fetch(req, env) {
    const u = new URL(req.url);
    if (req.headers.get('x-k') !== env.APP_TOKEN) return J({ error: 'unauthorized' }, 401);
    if (u.pathname === '/api/data') return J({ snap: JSON.parse((await env.KV.get('snap')) || 'null'), hist: JSON.parse((await env.KV.get('hist')) || '[]'), status: JSON.parse((await env.KV.get('status')) || 'null') });
    if (u.pathname === '/api/vapid') return J({ key: env.VAPID_PUBLIC });
    if (u.pathname === '/api/sync' && req.method === 'POST') return J(await sync(env));
    if (u.pathname === '/api/subscribe' && req.method === 'POST') {
      const s = await req.json(), subs = JSON.parse((await env.KV.get('subs')) || '[]').filter(x => x.endpoint !== s.endpoint);
      subs.push({ endpoint: s.endpoint }); await env.KV.put('subs', JSON.stringify(subs)); return J({ ok: true });
    }
    if (u.pathname === '/api/test-push' && req.method === 'POST') { await push(env); return J({ ok: true }); }
    return J({ error: 'not found' }, 404);
  },
};
