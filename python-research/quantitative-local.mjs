import { mountQuantitative } from './quantitative.mjs';

const session = new AbortController();
mountQuantitative(document, async (path, body, signal) => {
  const response = await fetch('/api' + path, {
    method: body ? 'POST' : 'GET',
    headers: body ? {'Content-Type':'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined,
    signal
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Research request failed');
  return data;
}, session.signal);
