import { listPath, pages, safeLink } from './client.mjs';

import { createQuantWorkspace, quantPages } from './quant-workspace.mjs';

const $ = selector => document.querySelector(selector);
const workspace = $('#workspace'), status = $('#status');
const size = 15;
let request, account, active, onLogout, sessionScope, quantWorkspace;

function el(tag, text, attributes = {}) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  return node;
}
const link = (text, route) => el('a', text, { href: '#' + route });
const docLink = row => link(row.event?.title || row.title || 'Document ' + row.id, 'document/' + row.id);
function button(text, action) {
  const node = el('button', text, {type:'button'});
  node.addEventListener('click', action);
  return node;
}
function section(title, ...nodes) {
  const card = el('article');
  card.append(el('h2', title), ...nodes);
  return card;
}
function list(rows, item) {
  if (!rows.length) return el('p', 'No records found.');
  const result = el('ol');
  for (const row of rows) {
    const li = el('li');
    li.append(...[item(row)].flat());
    result.append(li);
  }
  return result;
}
function details(title, data) {
  const panel = el('details');
  panel.append(el('summary', title), el('pre', JSON.stringify(data, null, 2)));
  return panel;
}
function field(form, name, title, options = {}) {
  const label = el('label', title);
  const input = el('input', undefined, {name, ...options});
  label.append(input);
  form.append(label);
  return input;
}
function formAction(form, action, signal) {
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const submit = form.querySelector('button:not([type])');
    if (submit) submit.disabled = true;
    status.textContent = 'Sending request…';
    try {
      await action(new FormData(form));
      if (!signal.aborted) status.textContent = '';
    } catch (error) {
      if (!signal.aborted) showError(error);
    } finally {
      if (submit) submit.disabled = false;
    }
  });
}
function showError(error) {
  if (error.status === 401) disconnect();
  status.textContent = error instanceof TypeError ? 'Could not connect to the API. Check the server and allowed origin.' : error.message;
}
function disconnect() {
  active?.abort();
  sessionScope?.abort();
  quantWorkspace = null;
  account = request = null;
  $('#session').hidden = false;
  $('#disconnect').hidden = true;
  $('nav').replaceChildren();
  workspace.replaceChildren();
  status.textContent = '';
}
function pager(page, offset, length, params = new URLSearchParams()) {
  const build = value => {
    const next = new URLSearchParams(params);
    next.set('offset', value);
    return page + '?' + next;
  };
  const controls = el('div', undefined, {class:'controls'});
  if (offset) controls.append(link('Previous page', build(Math.max(0, offset - size))));
  controls.append(el('small', 'Page ' + (Math.floor(offset / size) + 1)));
  if (length === size && offset + size <= 100000) controls.append(link('Next page', build(offset + size)));
  return controls;
}
const matterLink = row => link(row.title, 'matter/' + row.id);
const analysisLink = row => link('Analysis ' + row.id + ' · ' + row.status + ' · ' + row.provider, 'analysis/' + row.id);
const dates = row => el('small', ' · Publication ' + (row.event?.publication_date || 'unknown') +
  ' · Effective ' + (row.event?.effective_date || 'unknown') + ' · Retrieved ' + row.retrieved_at);

async function render() {
  if (!account) return;
  active?.abort();
  active = new AbortController();
  const {signal} = active;
  const call = (path, body) => request(path, body, signal);
  const [route, query = ''] = (location.hash.slice(1) || 'overview').split('?');
  const [page, id, revision] = route.split('/');
  const params = new URLSearchParams(query);
  const offset = Math.max(0, Math.min(100000, Number.parseInt(params.get('offset'), 10) || 0));
  const allowed = pages(account.role);
  const can = name => allowed.some(([key]) => key === name);
  const navLink = (key, title, selected) => {
    const item = link(title, key);
    if (selected) item.setAttribute('aria-current', 'page');
    return item;
  };
  const quantGroup = el('div', undefined, {class:'nav-group'});
  quantGroup.append(el('strong', 'Quantitative Research'));
  if (can('ai')) {
    for (const [key, title] of quantPages) {
      quantGroup.append(navLink('quant/' + key, title, page === 'quant' && id === key));
    }
  } else {
    quantGroup.append(el('small', 'Researcher access required'));
  }
  const intelligenceGroup = el('div', undefined, {class:'nav-group'});
  intelligenceGroup.append(el('strong', 'Intelligence Research'));
  for (const [key, title] of allowed) {
    intelligenceGroup.append(navLink(key, title, key === page));
  }
  $('nav').replaceChildren(quantGroup, intelligenceGroup);
  if (page === 'quant' && can('ai')) {
    status.textContent = 'Loading research workspace…';
    try {
      const signalForSession = sessionScope.signal;
      quantWorkspace ||= createQuantWorkspace(request, signalForSession, document.createElement('div'));
      const panel = await quantWorkspace;
      if (!signal.aborted) {
        if (panel.host.parentElement !== workspace) workspace.replaceChildren(panel.host);
        panel.select(quantPages.some(([key]) => key === id) ? id : 'overview');
        status.textContent = '';
      }
    } catch (error) {
      if (!signal.aborted) {
        quantWorkspace = null;
        showError(error);
      }
    }
    return;
  }
  const title = allowed.find(([key]) => key === page)?.[1] ||
    ({document:'Source document', matter:'Policy timeline', relationship:'Document relationship', analysis:'Analysis', job:'Analysis job'})[page];
  const view = el('div');
  view.append(el('h1', title || 'Workspace'));
  workspace.replaceChildren(view);
  status.textContent = 'Loading…';
  const readList = (path, filters) => call(listPath(path, offset, filters, size));
  try {
    if (page === 'overview') {
      const endpoints = ['/archive/documents?limit=5', '/archive/matters?limit=5', '/ready'];
      if (can('ai')) endpoints.push('/ai/analyses?limit=5');
      if (can('review')) endpoints.push('/ai/reviews/pending?limit=5');
      const result = await Promise.allSettled(endpoints.map(path => call(path)));
      const grid = el('div', undefined, {class:'grid'});
      const card = (index, label, display) => {
        const row = result[index];
        grid.append(section(label, row.status === 'fulfilled' ? display(row.value) : el('p', row.reason.message)));
      };
      card(0, 'Recent source documents', rows => list(rows, row => [docLink(row), dates(row)]));
      card(1, 'Policy matters', rows => list(rows, matterLink));
      card(2, 'Archive readiness', row => el('p', row.status));
      if (can('ai')) card(3, 'AI analyses · mock', rows => list(rows, analysisLink));
      if (can('review')) card(4, 'Pending human reviews', rows => list(rows, analysisLink));
      if (result.some(row => row.reason?.status === 401)) throw result.find(row => row.reason?.status === 401).reason;
      view.append(grid);
      const metrics = await call('/archive/overview');
      grid.prepend(section('Archive totals',
        el('p', metrics.documents + ' source documents · ' + metrics.events + ' canonical events · ' +
          metrics.matters + ' policy matters'),
        el('p', 'Latest revision ingested: ' + (metrics.latest_revision_ingested_at || 'Unavailable')),
        ...(metrics.pending_reviews === undefined ? [] : [el('p', metrics.pending_reviews + ' pending human reviews')])));
      grid.append(section('Recent archived retrievals', list(metrics.recent_retrievals,
        row => el('span', row.source_key + ' · ' + row.retrieved_at))));
      if (metrics.jobs) grid.append(section('Mock jobs by status',
        list(Object.entries(metrics.jobs), ([state, count]) => el('span', state + ' · ' + count))));
    } else if (page === 'feed' || page === 'archive') {
      const form = el('form');
      field(form, 'q', 'Search document text', {value:params.get('q') || '', maxlength:200});
      field(form, 'source', 'Source key', {value:params.get('source') || '', maxlength:128, placeholder:'federal_register'});
      form.append(el('button', 'Search'));
      form.addEventListener('submit', event => {
        event.preventDefault();
        location.hash = page + '?' + new URLSearchParams(new FormData(form));
      });
      view.append(form);
      const rows = await readList('/archive/documents', {q:params.get('q'), source:params.get('source')});
      view.append(section('Official source records', list(rows, row => [docLink(row), dates(row)])), pager(page, offset, rows.length, params));
    } else if (page === 'document') {
      const root = '/archive/documents/' + encodeURIComponent(id);
      const [row, revisions, related] = await Promise.all([
        call(root + (revision ? '/revisions/' + encodeURIComponent(revision) : '')),
        readList(root + '/revisions'), call(root + '/links')
      ]);
      const official = safeLink(row.event.html_url || row.event.source_url || row.event.url);
      view.append(section(row.event.title, dates(row), el('p', row.event.abstract || ''),
        ...(official ? [el('a', 'Open official document', {href:official, target:'_blank', rel:'noopener noreferrer'})] : []),
        details('Source metadata and provenance', row)));
      view.append(section('Revision history', list(revisions, item => [
        link('Revision ' + item.revision, 'document/' + id + '/' + item.revision), dates(item)
      ]), pager(route, offset, revisions.length)));
      view.append(section('Policy matters', list(related.matters, matterLink)),
        section('Relationships', list(related.relationships, item => link(item.relationship_type || 'Relationship ' + item.id, 'relationship/' + item.id))),
        section('Identity review', details('Archived identity observations', related.identity)));
      if (can('ai')) view.append(link('Analyze this revision', 'ai?' + new URLSearchParams({document:id, revision:row.revision})));
    } else if (page === 'policy') {
      const rows = await readList('/archive/matters');
      view.append(section('Policy matters', list(rows, matterLink)), pager(page, offset, rows.length));
    } else if (page === 'matter') {
      const row = await call('/archive/matters/' + encodeURIComponent(id) + '/timeline');
      view.append(section(row.matter.title, el('p', row.matter.description || ''),
        list(row.entries, item => [link(item.event.title, 'document/' + item.id + '/' + item.revision),
          el('span', ' · Revision ' + item.revision + ' · ' + (item.policy_status || 'uncertain')), dates(item)])),
        section('Relationships', list(row.relationships, item => link(item.relationship_type || 'Relationship ' + item.id, 'relationship/' + item.id))),
        details('Canonical events and membership', {events:row.canonical_events, documents:row.documents}));
    } else if (page === 'relationship') {
      const row = await call('/archive/relationships/' + encodeURIComponent(id));
      view.append(section('Relationship ' + id, link('Source document', 'document/' + row.source_document_id),
        el('span', ' · '), link('Target document', 'document/' + row.target_document_id), details('Relationship and review metadata', row)));
    } else if (page === 'ai' && can('ai')) {
      const form = el('form');
      field(form, 'document', 'Document ID', {type:'number', min:1, required:'', value:params.get('document') || ''});
      field(form, 'revision', 'Revision (optional)', {type:'number', min:1, value:params.get('revision') || ''});
      form.append(el('button', 'Queue mock analysis'));
      formAction(form, async data => {
        const body = {document_id:Number(data.get('document'))};
        if (data.get('revision')) body.revision = Number(data.get('revision'));
        const job = await call('/ai/jobs', body);
        location.hash = 'job/' + job.id;
      }, signal);
      view.append(section('Deterministic mock inference', form, link('Find a source document', 'archive')));
      const rows = await readList('/ai/analyses');
      view.append(section('Analyses', list(rows, analysisLink)), pager(page, offset, rows.length));
    } else if (page === 'job' && can('ai')) {
      const row = await call('/ai/jobs/' + encodeURIComponent(id));
      view.append(section('Mock job ' + id + ' · ' + row.status, button('Refresh status', render),
        link(' Browse completed analyses', 'ai'), details('Job metadata', row)));
    } else if (page === 'review' && can('review')) {
      const rows = await readList('/ai/reviews/pending');
      view.append(section('Pending human reviews', list(rows, analysisLink)), pager(page, offset, rows.length));
    } else if (page === 'analysis' && can('ai')) {
      const path = '/ai/analyses/' + encodeURIComponent(id);
      const [row, evidence] = await Promise.all([call(path), call(path + '/evidence')]);
      view.append(section('Mock analysis ' + id + ' · ' + row.status,
        link('Archived source revision', 'document/' + row.document_id + '/' + row.revision),
        el('pre', JSON.stringify(row.output, null, 2)),
        details('Provider and model', {provider:row.provider, model:row.model})),
        section('Verified evidence', list(evidence, item => details('Citation ' + item.id, item))));
      if (can('review')) {
        const reviews = await call(path + '/reviews');
        const form = el('form');
        const choice = el('select', undefined, {name:'outcome', 'aria-label':'Decision'});
        choice.append(el('option', 'Approve', {value:'approved'}), el('option', 'Reject', {value:'rejected'}));
        form.append(choice);
        field(form, 'rationale', 'Rationale', {required:'', maxlength:2000});
        form.append(el('button', 'Record decision'));
        formAction(form, async data => {
          if (!data.get('rationale').trim()) throw new Error('Enter a rationale.');
          await call(path + '/reviews', Object.fromEntries(data));
          await render();
        }, signal);
        view.append(section('Human review', form, list(reviews, item => el('span',
          item.outcome + ' · ' + item.rationale + ' · ' + (item.created_at || '') + ' · ' + item.reviewer))));
      }
    } else if (page === 'usage' && can('usage')) {
      const [usage, ready] = await Promise.all([readList('/ai/usage'), call('/ready')]);
      const counts = new Map();
      for (const item of usage.attempts) counts.set(item.status, (counts.get(item.status) || 0) + 1);
      const graph = [...counts].map(([state, count]) => {
        const entry = el('p', state + ' ');
        entry.append(el('meter', undefined, {min:0, max:usage.attempts.length, value:count, 'aria-label':state}), el('span', String(count)));
        return entry;
      });
      view.append(section('Archive readiness', el('p', ready.status)),
        section('Mock processing attempts on this page', ...graph, el('p', 'Recorded attempts: ' + usage.attempt_count),
          details('Token and cost totals', usage.totals), details('Attempt records', usage.attempts)),
        pager(page, offset, usage.attempts.length));
      if (account.role === 'administrator') view.append(details('Service configuration', await call('/admin/status')));
    } else if (page === 'account') {
      view.append(section('Active account', el('p', account.subject), el('p', 'Archive role: ' + account.role),
        el('p', 'Sign out to end your workspace session.')));
    } else {
      view.append(el('p', 'This workspace is unavailable for your role.'));
    }
    if (!signal.aborted) status.textContent = '';
  } catch (error) {
    if (!signal.aborted) showError(error);
  }
}

export async function connect(session, logout) {
  status.textContent = 'Connecting…';
  try {
    account = await session('/account', undefined, AbortSignal.timeout(10000));
    request = async (...args) => {
      try { return await session(...args); }
      catch (error) { if (error.status === 401) showError(error); throw error; }
    };
    sessionScope = new AbortController();
    onLogout = logout;
    $('#session').hidden = true;
    $('#disconnect').hidden = false;
    await render();
  } catch (error) {
    showError(error);
  }
}

$('#disconnect').addEventListener('click', async () => {
  const logout = onLogout;
  disconnect();
  try {
    await logout?.();
  } catch {
    status.textContent = 'Workspace signed out. The identity provider could not complete sign-out.';
  }
});
window.addEventListener('hashchange', render);
