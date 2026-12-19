export const navigation = [
  ['overview', 'Overview'], ['feed', 'Intelligence feed'], ['archive', 'Historical archive'],
  ['policy', 'Policy research'], ['ai', 'AI research', 1], ['review', 'Review workspace', 2],
  ['usage', 'Usage and status', 1], ['account', 'Account']
];
const roles = ['viewer', 'researcher', 'reviewer', 'administrator'];

export function pages(role) {
  return navigation.filter(([, , level = 0]) => roles.indexOf(role) >= level);
}

export function safeLink(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

export function apiClient(origin, token, transport = fetch) {
  const url = new URL(origin);
  if (safeLink(origin) === null || url.href !== url.origin + '/' ||
      (url.protocol !== 'https:' && !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname))) {
    throw new Error('Use an HTTPS API origin or a local loopback address.');
  }
  return async function request(path, body, signal) {
    const bearer = typeof token === 'function' ? await token() : token;
    signal?.throwIfAborted();
    const response = await transport(url.origin + '/api/v1' + path, {
      headers: { Authorization: 'Bearer ' + bearer, ...(body && { 'Content-Type': 'application/json' }) },
      method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
      redirect: 'error', credentials: 'omit', signal
    });
    const data = await response.json().catch(() => null);
    if (!response.ok || data === null) {
      const error = new Error(response.status === 401 ? 'Session expired or invalid. Connect with a fresh access token.'
        : response.status === 403 ? 'Your account does not have permission for this operation.'
        : data?.error?.message || 'The API returned an unexpected response.');
      error.status = response.status;
      throw error;
    }
    return data;
  };
}

export function listPath(path, offset, filters = {}, limit = 15) {
  const params = new URLSearchParams({ limit, offset });
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  return path + '?' + params;
}
