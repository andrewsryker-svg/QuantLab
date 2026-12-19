import test from 'node:test';
import assert from 'node:assert/strict';
import { apiClient, listPath, pages, safeLink } from '../client.mjs';

test('role navigation follows the API role', () => {
  assert.deepEqual(pages('unknown'), []);
  assert.equal(pages('viewer').some(([id]) => id === 'ai'), false);
  assert.equal(pages('researcher').some(([id]) => id === 'review'), false);
  assert.equal(pages('reviewer').some(([id]) => id === 'review'), true);
});
test('search filters and pagination are encoded', () => {
  assert.equal(listPath('/archive/documents', 15, {q:'wind & solar'}), '/archive/documents?limit=15&offset=15&q=wind+%26+solar');
});
test('untrusted links and insecure remote API origins are blocked', () => {
  assert.equal(safeLink('javascript:alert(1)'), null);
  assert.equal(safeLink('https://user@example.org/'), null);
  assert.throws(() => apiClient('http://example.org', 'x'));
});
test('mutation sends bearer and JSON with redirects disabled', async () => {
  const request = apiClient('http://127.0.0.1:8766', 'token', async (url, options) => {
    assert.match(url, /\/api\/v1\/ai\/jobs$/);
    assert.equal(options.redirect, 'error');
    assert.equal(options.headers.Authorization, 'Bearer token');
    assert.deepEqual(JSON.parse(options.body), {document_id:1});
    return new Response('{"id":1}', {status:202});
  });
  assert.deepEqual(await request('/ai/jobs', {document_id:1}), {id:1});
});
test('expired, forbidden and malformed responses surface clean errors', async () => {
  for (const [code, message] of [[401,/fresh access token/],[403,/permission/],[200,/unexpected/]]) {
    const request = apiClient('https://example.org', 'token', async () => new Response('invalid', {status:code}));
    await assert.rejects(request('/account'), message);
  }
});
