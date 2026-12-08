const http = require('http'), fs = require('fs'), path = require('path'), assert = require('assert');
const { chromium } = require('playwright');
const snap = { t: Date.now(), courses: [
  { id: 7, name: 'Algebra', pct: 88, cats: [{ name: 'HW', weight: 40 }, { name: 'Tests', weight: 60 }],
    asg: [{ id: 1, cat: 'HW', name: 'HW1', score: 9, total: 10 }, { id: 2, cat: 'Tests', name: 'Test1', score: 80, total: 100 }] },
  { id: 8, name: 'History', pct: 95, cats: [], asg: [{ id: 3, cat: 'x', name: 'Essay', score: 95, total: 100 }] }] };
const data = { snap, hist: [{ t: 1e12, g: { 7: 80 } }, { t: 1e12 + 1e9, g: { 7: 86 } }], status: { ok: true } };
const types = { '.html': 'text/html', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json' };
const srv = http.createServer((q, s) => {
  if (q.url === '/api/data') { assert.equal(q.headers['x-k'], 'tok'); s.setHeader('content-type', 'application/json'); return s.end(JSON.stringify(data)); }
  const u = q.url.split('?')[0], f = path.join('public', u === '/' ? 'index.html' : u);
  if (!fs.existsSync(f)) { s.statusCode = 404; return s.end(); }
  s.setHeader('content-type', types[path.extname(f)] || 'text/plain'); s.end(fs.readFileSync(f));
}).listen(0, async () => {
  const b = await chromium.launch(), p = await (await b.newContext({ viewport: { width: 390, height: 800 }, serviceWorkers: 'block' })).newPage();
  const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text()));
  await p.goto(`http://localhost:${srv.address().port}/?k=tok`);
  await p.waitForSelector('#cl .r');
  const txt = s => p.textContent(s);
  assert.match(await txt('#cl'), /Algebra.*84\.00% B/);
  assert.match(await txt('#cl'), /History.*95\.00% A/);
  assert.match(await txt('#gpa'), /Unweighted: 3\.50/);                       // (3.0 + 4.0)/2
  await p.selectOption('#gpa select[data-lv="8"]', 'ap');
  assert.match(await txt('#gpa'), /picks: 4\.00/);                            // (3.0 + 5.0)/2
  // what-if: set Test1 to 100 -> 0.9*40+1*60 = 96
  await p.fill('input[data-a="2"]', '100');
  assert.match(await txt('#dt'), /96\.00% A/);
  assert.match(await p.textContent('#cl'), /84\.00%/);                        // real data untouched
  await p.click('#xr'); assert.match(await txt('#dt'), /84\.00% B/);
  // final calculator: current 84, final 20%, target 90 -> (90-.8*84)/.2 = 114 -> impossible
  assert.match(await txt('#fo'), /Impossible/);
  await p.selectOption('#ft', '80'); assert.match(await txt('#fo'), /You need 64\.00%/);
  assert.match(await p.innerHTML('#gr'), /<polyline/);                         // graph
  assert.deepEqual(errs, []);
  console.log('ui tests passed');
  await b.close(); srv.close();
});
