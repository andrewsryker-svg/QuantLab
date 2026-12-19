import test from 'node:test';
import assert from 'node:assert/strict';
import { authSession } from '../auth.mjs';

function setup(search = '', changes = {}) {
  const calls = [];
  const at = {origin:'https://lab.example', pathname:'/', hash:'#archive', search};
  const config = {auth0Domain:'tenant.auth0.com', clientId:'client', audience:'api', apiOrigin:at.origin};
  const auth = authSession(config, options => {
    calls.push(options);
    return {
      getTokenSilently: async () => 'access',
      loginWithRedirect: async value => calls.push(value),
      handleRedirectCallback: async () => ({appState:{route:'#archive'}}),
      logout: async value => calls.push(value),
      ...changes
    };
  }, at, value => calls.push(value));
  return { auth, calls };
}

test('starts login with a fixed redirect and memory token cache', async () => {
  const {auth, calls} = setup();
  await auth.login();
  assert.equal(calls[0].cacheLocation, 'memory');
  assert.equal(calls[0].useRefreshTokens, true);
  assert.equal(calls[0].authorizationParams.redirect_uri, 'https://lab.example/');
  assert.deepEqual(calls[1], {appState:{route:'#archive'}});
});

test('callback restores the validated route and scrubs OAuth query', async () => {
  const {auth, calls} = setup('?code=foo&state=bar');
  assert.equal(await auth.restore(), true);
  assert.equal(calls[1], 'https://lab.example/#archive');
});

test('invalid callback is scrubbed and provider errors are sanitized', async () => {
  const {auth, calls} = setup('?code=foo', {
    handleRedirectCallback: async () => { throw new Error('private payload'); }
  });
  await assert.rejects(auth.restore(), /could not be verified/);
  assert.equal(calls[1], 'https://lab.example/');
});

test('restores and renews via SDK, and signs out at the configured origin', async () => {
  const {auth, calls} = setup();
  assert.equal(await auth.restore(), true);
  assert.equal(await auth.token(), 'access');
  await auth.logout();
  assert.deepEqual(calls[1], {logoutParams:{returnTo:'https://lab.example/'}});
});

test('a missing or expired session returns to sign-in', async () => {
  const {auth} = setup('', {
    getTokenSilently: async () => { throw {error:'login_required'}; }
  });
  assert.equal(await auth.restore(), false);
  await assert.rejects(auth.token(), {status:401});
});
