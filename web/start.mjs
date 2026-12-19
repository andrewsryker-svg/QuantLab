import { connect } from './app.mjs';
import { authSession } from './auth.mjs';
import { apiClient } from './client.mjs';

const status = document.querySelector('#status');
const signIn = document.querySelector('#sign-in');
document.querySelector('#disconnect').textContent = 'Sign out';
try {
  const response = await fetch('./config.json', {cache:'no-store'});
  if (!response.ok) throw new Error();
  const config = await response.json();
  const auth = authSession(config, options => new window.auth0.Auth0Client(options),
    location, url => history.replaceState(null, '', url));
  const request = apiClient(config.apiOrigin, auth.token);
  signIn.addEventListener('click', async () => {
    signIn.disabled = true;
    try {
      await auth.login();
    } catch {
      status.textContent = 'Could not start sign-in. Try again.';
      signIn.disabled = false;
    }
  });
  signIn.disabled = false;
  status.textContent = 'Checking session…';
  try {
    const restored = await auth.restore();
    status.textContent = '';
    if (restored) await connect(request, auth.logout);
  } catch (error) {
    status.textContent = error.message;
  }
} catch {
  status.textContent = 'Sign-in is unavailable. Check the workspace configuration.';
}
