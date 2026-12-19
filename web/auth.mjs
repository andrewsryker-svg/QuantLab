const sessionErrors = new Set(['login_required', 'interaction_required', 'consent_required', 'missing_refresh_token']);

export function authSession(config, createClient, location, replaceURL) {
  const domain = config.auth0Domain;
  if (typeof domain !== 'string' || !/^[a-z0-9]+(?:[.-][a-z0-9]+)+$/i.test(domain) ||
      !config.clientId || !config.audience || typeof config.apiOrigin !== 'string') {
    throw new Error('Configure the public identity provider settings before signing in.');
  }
  const redirect = new URL(location.pathname, location.origin).href;
  const client = createClient({
    domain, clientId: config.clientId, cacheLocation: 'memory',
    useRefreshTokens: true, useRefreshTokensFallback: true,
    workerUrl: new URL('./auth0.worker.js', redirect).href,
    authorizationParams: { audience: config.audience, redirect_uri: redirect }
  });

  async function token() {
    try {
      return await client.getTokenSilently();
    } catch {
      const error = new Error('Your session could not be renewed. Sign in again.');
      error.status = 401;
      throw error;
    }
  }

  return {
    token,
    async restore() {
      const query = new URLSearchParams(location.search);
      if (['code', 'state', 'error'].some(key => query.has(key))) {
        try {
          const result = await client.handleRedirectCallback();
          const target = result.appState?.route;
          replaceURL(redirect + (/^#[a-z][a-z0-9/?&=%._+-]*$/i.test(target || '') ? target : ''));
          return true;
        } catch {
          replaceURL(redirect);
          throw new Error('Sign-in could not be verified. Start a new sign-in.');
        }
      }
      try {
        await client.getTokenSilently();
        return true;
      } catch (error) {
        if (!sessionErrors.has(error.error)) throw new Error('Could not restore the sign-in session.');
        return false;
      }
    },
    login: () => client.loginWithRedirect({appState:{route:location.hash}}),
    logout: () => client.logout({logoutParams:{returnTo:redirect}})
  };
}
