# Grade tracker (personal)

Cloudflare Worker (free) syncs Infinite Campus every 10 min, stores data in KV, sends push when a new grade posts. App is a PWA served by the same Worker.

## One-time setup (on a computer with Node)
1. Free account at cloudflare.com. `npx wrangler login`
2. `npx wrangler kv namespace create KV` -> paste the id into `wrangler.toml`
3. `node scripts/gen-vapid.mjs` -> prints VAPID_PUBLIC, VAPID_PRIVATE_JWK, APP_TOKEN
4. Add secrets, one command each (paste value when asked):
   `npx wrangler secret put NAME` for: IC_BASE_URL, IC_APP_NAME, IC_USERNAME, IC_PASSWORD, APP_TOKEN, VAPID_PRIVATE_JWK
   and VAPID_PUBLIC (also a secret, fine)
5. `npx wrangler deploy` -> prints your https://grade-tracker.<you>.workers.dev URL
6. On your phone in Chrome open `<url>/?k=<APP_TOKEN>` -> menu -> Install app -> tap "Enable notifications".

Test connection first on your own computer: create grade-tracker/.env with the 4 IC_ values, then `node scripts/ic-test.mjs`. (Do not run it in GitHub Actions on a public repo: logs would show your grades.)
Tests: `node test/grade.test.mjs`

Tests (no network): `node test/grade.test.mjs && node test/worker.test.mjs`
