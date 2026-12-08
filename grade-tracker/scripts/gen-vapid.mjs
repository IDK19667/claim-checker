// node scripts/gen-vapid.mjs  -> prints the 3 secrets to add in Cloudflare
const { publicKey, privateKey } = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign']);
const raw = Buffer.from(await crypto.subtle.exportKey('raw', publicKey)).toString('base64url');
console.log('VAPID_PUBLIC=' + raw);
console.log('VAPID_PRIVATE_JWK=' + JSON.stringify(await crypto.subtle.exportKey('jwk', privateKey)));
console.log('APP_TOKEN=' + crypto.randomUUID().replace(/-/g, ''));
