#!/usr/bin/env node
// Infinite Campus connection test. Zero dependencies (Node 20+).
// Logs in the way the official mobile app does (verify.jsp?nonBrowser=true),
// then prints courses, grades and recent assignments.
//
// Needs in env (or .env next to package root):
//   IC_BASE_URL   e.g. https://yourdistrict.infinitecampus.org
//   IC_APP_NAME   e.g. yourdistrict   (the part before .jsp in your portal login URL)
//   IC_USERNAME, IC_PASSWORD
import { readFileSync, existsSync } from 'node:fs';

if (existsSync('.env')) {
  for (const line of readFileSync('.env', 'utf8').split('\n')) {
    const m = line.match(/^\s*([A-Z_]+)\s*=\s*(.*?)\s*$/);
    if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, '');
  }
}

const base = (process.env.IC_BASE_URL || '').replace(/\/+$/, '').replace(/\/campus.*$/, '');
const appName = process.env.IC_APP_NAME;
const user = process.env.IC_USERNAME;
const pass = process.env.IC_PASSWORD;
if (!base || !appName || !user || !pass) {
  console.error('Missing IC_BASE_URL, IC_APP_NAME, IC_USERNAME or IC_PASSWORD.');
  process.exit(2);
}

const jar = new Map();
async function ic(path, opts = {}) {
  const res = await fetch(base + path, {
    ...opts,
    redirect: 'manual',
    headers: {
      'User-Agent': 'Mozilla/5.0 (Linux; Android 14) grade-tracker',
      Accept: 'application/json, text/plain, */*',
      Cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; '),
      ...(opts.headers || {}),
    },
  });
  for (const c of res.headers.getSetCookie?.() || []) {
    const [kv] = c.split(';');
    const i = kv.indexOf('=');
    jar.set(kv.slice(0, i).trim(), kv.slice(i + 1).trim());
  }
  return res;
}

function fail(msg) { console.error('\nFAILED: ' + msg); process.exit(1); }

// 1. Look at the login page for signs of SSO.
const page = await ic(`/campus/portal/students/${encodeURIComponent(appName)}.jsp`);
const html = page.status === 200 ? await page.text() : '';
const sso = /saml|sso|oauth|accounts\.google|login\.microsoftonline|clever/i.test(html);
console.log(`Login page: HTTP ${page.status}${sso ? ' (SSO buttons detected)' : ''}`);
if (page.status === 404) fail('Login page not found. IC_APP_NAME is probably wrong.');

// 2. Log in (same call the official app makes).
const body = new URLSearchParams({ username: user, password: pass, appName, portalLoginPage: 'students' });
const login = await ic('/campus/verify.jsp?nonBrowser=true', {
  method: 'POST',
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body,
});
const loginText = await login.text();
if (/password-error|error/i.test(loginText) && !/success/i.test(loginText)) {
  fail(sso
    ? 'Username/password login was refused and this district shows SSO. Direct login is likely blocked: use manual entry / CSV import.'
    : 'Wrong username or password (or account locked).');
}
if (/captcha/i.test(loginText)) fail('Login asked for a captcha. Automated login is blocked here.');
console.log('Login: OK');

async function json(path) {
  const r = await ic(path);
  if (r.status !== 200) throw new Error(`${path} -> HTTP ${r.status}`);
  return r.json();
}

// 3. Grades.
let grades;
try { grades = await json('/campus/resources/portal/grades'); }
catch (e) { fail('Logged in but could not read grades: ' + e.message); }

const sections = new Set();
for (const enr of grades) {
  for (const term of enr.terms || []) {
    console.log(`\n== ${term.termName} ==`);
    for (const c of term.courses || []) {
      sections.add(c.sectionID);
      const t = (c.gradingTasks || []).find(g => g.progressPercent != null || g.percent != null || g.score) || {};
      const pct = t.progressPercent ?? t.percent;
      const letter = t.progressScore ?? t.score ?? '';
      console.log(`  ${c.courseName.padEnd(34)} ${pct != null ? pct + '%' : '--'} ${letter}`.trimEnd());
    }
  }
}

// 4. Assignments (newest 10).
try {
  const a = await json('/campus/api/portal/assignment/listView');
  console.log(`\nAssignments found: ${a.length}. Most recent scored:`);
  a.filter(x => x.scorePoints != null || x.score != null)
    .sort((x, y) => new Date(y.scoreModifiedDate || y.dueDate) - new Date(x.scoreModifiedDate || x.dueDate))
    .slice(0, 10)
    .forEach(x => console.log(`  ${(x.courseName || '').slice(0, 20).padEnd(20)} ${x.assignmentName.slice(0, 30).padEnd(30)} ${x.scorePoints ?? x.score}/${x.totalPoints ?? '?'}`));
} catch (e) { console.log('\nAssignments: not available (' + e.message + ')'); }

// 5. Category weights for one class.
const first = [...sections][0];
if (first) {
  try {
    const d = await json(`/campus/resources/portal/grades/detail/${first}`);
    const cats = (d.details || []).flatMap(x => x.categories || []);
    console.log(`\nCategories for section ${first}: ` +
      (cats.map(c => `${c.name}${c.weight != null ? ` ${c.weight}%` : ''}`).join(', ') || 'none returned'));
  } catch (e) { console.log('\nCategory weights: not available (' + e.message + ')'); }
}
console.log('\nConnection test passed.');
