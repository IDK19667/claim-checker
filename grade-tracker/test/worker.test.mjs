// End-to-end test of the Worker against a fake Infinite Campus + fake push service.
import http from 'node:http';
import assert from 'node:assert/strict';
import worker from '../src/worker.js';

let score2 = null, pushes = 0, loginOk = true;
const srv = http.createServer((req, res) => {
  const j = o => { res.setHeader('content-type', 'application/json'); res.end(JSON.stringify(o)); };
  if (req.url.startsWith('/push')) { pushes++; assert.match(req.headers.authorization, /^vapid t=.+\..+\..+, k=.+/); res.statusCode = 201; return res.end(); }
  if (req.url.startsWith('/campus/verify.jsp')) {
    if (!loginOk) return res.end('<html>password-error</html>');
    res.setHeader('set-cookie', ['JSESSIONID=abc; Path=/']); return res.end('<html>success</html>');
  }
  if (req.headers.cookie !== 'JSESSIONID=abc') { res.statusCode = 302; return res.end(); }
  if (req.url === '/campus/resources/portal/grades') return j([{ terms: [{ termName: 'Q1', courses: [{ sectionID: 7, courseName: 'Algebra', gradingTasks: [{ progressPercent: 88.5, progressScore: 'B+' }] }] }] }]);
  if (req.url === '/campus/resources/portal/grades/detail/7') return j({ details: [{ categories: [
    { name: 'HW', weight: 40, assignments: [{ assignmentID: 1, assignmentName: 'HW1', scorePoints: 9, totalPoints: 10 }] },
    { name: 'Tests', weight: 60, assignments: [{ assignmentID: 2, assignmentName: 'Test1', scorePoints: score2, totalPoints: 100 }] }] }] });
  res.statusCode = 404; res.end();
});
await new Promise(r => srv.listen(0, r));
const port = srv.address().port;

const store = new Map();
const KV = { get: async k => store.get(k) ?? null, put: async (k, v) => void store.set(k, v) };
const kp = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign']);
const env = { KV, IC_BASE_URL: `http://localhost:${port}`, IC_APP_NAME: 'x', IC_USERNAME: 'u', IC_PASSWORD: 'p', APP_TOKEN: 'tok',
  VAPID_PUBLIC: Buffer.from(await crypto.subtle.exportKey('raw', kp.publicKey)).toString('base64url'),
  VAPID_PRIVATE_JWK: JSON.stringify(await crypto.subtle.exportKey('jwk', kp.privateKey)) };
const call = (path, method = 'GET', body, k = 'tok') => worker.fetch(new Request('http://app' + path, { method, body, headers: { 'x-k': k } }), env).then(r => r.json().then(d => [r.status, d]));

assert.equal((await call('/api/data', 'GET', null, 'wrong'))[0], 401);               // auth
await call('/api/subscribe', 'POST', JSON.stringify({ endpoint: `http://localhost:${port}/push/1` }));

let [, r] = await call('/api/sync', 'POST');                                          // 1st sync: no push
assert.equal(r.ok, true); assert.equal(pushes, 0);
let [, d] = await call('/api/data');
assert.equal(d.snap.courses[0].asg.length, 2); assert.equal(d.snap.courses[0].cats[1].weight, 60);
assert.equal(d.snap.courses[0].asg[1].score, null);

[, r] = await call('/api/sync', 'POST'); assert.equal(pushes, 0);                    // unchanged: no push
score2 = 95;
[, r] = await call('/api/sync', 'POST');                                              // new grade: push
assert.equal(r.fresh.length, 1); assert.equal(r.fresh[0].name, 'Test1'); assert.equal(pushes, 1);
[, d] = await call('/api/data'); assert.equal(d.status.ok, true);

loginOk = false;                                                                      // bad login: defined failure, old data kept
[, r] = await call('/api/sync', 'POST'); assert.equal(r.ok, false);
[, d] = await call('/api/data'); assert.equal(d.status.ok, false); assert.ok(d.snap.courses.length === 1);
srv.close(); console.log('worker end-to-end tests passed');
