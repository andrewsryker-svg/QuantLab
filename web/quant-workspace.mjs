import { mountQuantitative } from './quantitative.mjs';

export const quantPages = [
  ['overview', 'Overview'],
  ['monte', 'Monte Carlo Simulations'],
  ['builder', 'Portfolio Construction'],
  ['optimizer', 'Portfolio Optimization'],
  ['risk', 'Risk Analysis'],
  ['factors', 'Factor Models'],
  ['backtesting', 'Backtesting']
];

export async function createQuantWorkspace(request, signal, container) {
  const response = await fetch('./dashboard.html', {signal});
  if (!response.ok) throw new Error('The quantitative workspace assets are unavailable.');
  const source = new DOMParser().parseFromString(await response.text(), 'text/html');
  const host = document.createElement('div');
  const root = host.attachShadow({mode:'open'});
  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = './quantitative.css';
  const layout = document.createElement('div');
  layout.className = 'embedded';
  layout.append(document.importNode(source.querySelector('.top'), true),
                document.importNode(source.querySelector('.shell'), true));
  const region = layout.querySelector('main');
  region.setAttribute('role', 'region');
  region.setAttribute('aria-label', 'Quantitative results');
  root.append(stylesheet, layout);
  container.replaceChildren(host);
  const workspace = mountQuantitative(root, (path, body, abort) => request('/quant' + path, body, abort), signal);
  return {host, ...workspace};
}
