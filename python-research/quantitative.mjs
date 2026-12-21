export function mountQuantitative(root, request, signal) {
const $=id=>root.getElementById(id);
const charts = new Map();
let frontierResult, monteResult;const fmt=(x,n=2)=>x==null?'—':Number(x).toLocaleString(undefined,{maximumFractionDigits:n,minimumFractionDigits:n});const pct=x=>x==null?'—':(100*x).toFixed(2)+'%';
const dates = document.createElement('div');
dates.className = 'toolbar';
dates.innerHTML = '<div class="field"><label for="researchStart">Research start (optional)</label><input id="researchStart" type="date"></div><div class="field"><label for="researchEnd">Research end (optional)</label><input id="researchEnd" type="date"></div><span class="hint">Applies to portfolio, risk, factors and optimization. Hosted research may require a shorter history.</span>';
$('builder').querySelector('.toolbar').after(dates);
async function api(path, data) {
  if (data && ['/api/research', '/api/compare', '/api/optimize'].includes(path)) {
    if ($('researchStart').value) data.start_date = $('researchStart').value;
    if ($('researchEnd').value) data.end_date = $('researchEnd').value;
  }
  return request(path.replace(/^\/api/, ''), data, signal);
}
function select(page) {
  root.querySelectorAll('#nav button').forEach(button => button.classList.toggle('active', button.dataset.page === page));
  root.querySelectorAll('.page').forEach(panel => panel.classList.toggle('active', panel.id === page));
  redraw();
}
$('nav').onclick = event => {
  const button = event.target.closest('button');
  if (button) select(button.dataset.page);
};
function draw(id,series){charts.set(id,series);const c=$(id),dpr=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;c.width=w*dpr;c.height=h*dpr;let x=c.getContext('2d');x.scale(dpr,dpr);x.clearRect(0,0,w,h);if(!series.length)return;let all=series.flatMap(s=>s.values).filter(Number.isFinite),lo=Math.min(...all),hi=Math.max(...all);if(lo===hi){lo--;hi++}const L=48,R=12,T=14,B=25; x.font='10px sans-serif';x.strokeStyle='#e7e9eb';x.fillStyle='#70757a';for(let k=0;k<5;k++){let y=T+k*(h-T-B)/4,v=hi-k*(hi-lo)/4;x.beginPath();x.moveTo(L,y);x.lineTo(w-R,y);x.stroke();x.fillText(fmt(v,3),2,y+3)}series.forEach((s,j)=>{x.strokeStyle=['#325bd6','#0d8874','#bd4b45','#8b61bd','#d08828'][j%5];x.beginPath();s.values.forEach((v,i)=>{let px=L+i/Math.max(1,s.values.length-1)*(w-L-R),py=T+(hi-v)/(hi-lo)*(h-T-B);i?x.lineTo(px,py):x.moveTo(px,py)});x.stroke()})}
function table(id,labels,matrix){$(id).innerHTML='<table><thead><tr><th>Asset</th>'+labels.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+matrix.map((r,i)=>'<tr><td>'+labels[i]+'</td>'+r.map(v=>'<td>'+(v==null?'undefined':fmt(v,4))+'</td>').join('')+'</tr>').join('')+'</tbody></table>'}
function show(result){let r=result.risk;let metrics=[['Annualized volatility',pct(r.volatility_annualized)],['Maximum drawdown',pct(r.max_drawdown)],['Historical VaR 95%',pct(r.historical_95.var_loss)],['Gaussian VaR 95%',pct(r.gaussian_95.var_loss)],['Historical ES 95%',pct(r.historical_95.expected_shortfall_loss)],['Gaussian ES 95%',pct(r.gaussian_95.expected_shortfall_loss)]];$('overviewMetrics').innerHTML=metrics.map(x=>'<div class="metric"><small>'+x[0]+'</small><strong>'+x[1]+'</strong><small>decimal return convention</small></div>').join('');let wealth=1,curve=[];result.returns.forEach(v=>{wealth*=1+v;curve.push(wealth)});draw('perf',[{values:curve}]);$('configuration').textContent=result.model+' · '+result.risk.assets.join(', ')+' · '+result.policy+' · '+result.dates[0]+' to '+result.dates.at(-1);$('tail').innerHTML='Historical VaR 95% / ES 95%: '+pct(r.historical_95.var_loss)+' / '+pct(r.historical_95.expected_shortfall_loss)+'<br>Gaussian VaR 95% / ES 95%: '+pct(r.gaussian_95.var_loss)+' / '+pct(r.gaussian_95.expected_shortfall_loss)+'<br>Historical VaR 99% / ES 99%: '+pct(r.historical_99.var_loss)+' / '+pct(r.historical_99.expected_shortfall_loss)+'<br>Gaussian VaR 99% / ES 99%: '+pct(r.gaussian_99.var_loss)+' / '+pct(r.gaussian_99.expected_shortfall_loss);$('riskMetrics').innerHTML=[['Daily volatility',pct(r.volatility_daily)],['Annualized volatility',pct(r.volatility_annualized)],['Max drawdown',pct(r.max_drawdown)],['Historical VaR 95%',pct(r.historical_95.var_loss)],['Gaussian VaR 95%',pct(r.gaussian_95.var_loss)],['Historical ES 95%',pct(r.historical_95.expected_shortfall_loss)],['Gaussian ES 95%',pct(r.gaussian_95.expected_shortfall_loss)],['Historical VaR 99%',pct(r.historical_99.var_loss)],['Gaussian VaR 99%',pct(r.gaussian_99.var_loss)]].map(x=>'<div class="metric"><small>'+x[0]+'</small><strong>'+x[1]+'</strong></div>').join('');table('cov',r.assets,r.covariance);table('corr',r.assets,r.correlation);$('contrib').innerHTML='<table><thead><tr><th>Asset</th><th>Marginal</th><th>Component</th><th>Share</th></tr></thead><tbody>'+r.assets.map((a,i)=>'<tr><td>'+a+'</td><td>'+fmt(r.contributions.marginal[i],5)+'</td><td>'+fmt(r.contributions.component[i],5)+'</td><td>'+pct(r.contributions.percentage[i])+'</td></tr>').join('')+'</tbody></table>';let b=r.backtest;$('backtest').innerHTML=b?`Prior-only ${b.window}-observation window; ${b.evaluation_observations} evaluations<br>Breaches: ${b.breach_count}; observed ${pct(b.observed_breach_rate)} vs expected ${pct(b.expected_breach_rate)}<br>Dates: ${b.breach_dates.join(', ')||'none'}`:'Need more observations';let f=result.factor_fit;$('factorMetrics').innerHTML=[['Model',result.model],['R²',fmt(f.r_squared,4)],['Adjusted R²',fmt(f.adjusted_r_squared,4)],['Evaluation period',result.attribution.evaluation.join(' → ') ]].map(x=>'<div class="metric"><small>'+x[0]+'</small><strong class="factor-value">'+x[1]+'</strong></div>').join('');$('coef').innerHTML='<table><thead><tr><th>Term</th><th>Estimate</th><th>SE</th><th>p</th></tr></thead><tbody>'+f.coefficients.map(c=>'<tr><td>'+c.name+'</td><td>'+fmt(c.value,5)+'</td><td>'+fmt(c.standard_error,5)+'</td><td>'+fmt(c.p_value,4)+'</td></tr>').join('')+'</tbody></table>';let a=result.attribution;let totals=[['Risk free',a.totals.risk_free],['Alpha',a.totals.alpha],...a.totals.factors,['Residual',a.totals.residual]];$('attribution').innerHTML='<table><tbody>'+totals.map(x=>'<tr><td>'+x[0]+'</td><td>'+fmt(x[1],5)+'</td></tr>').join('')+'<tr><th>Actual arithmetic sum</th><th>'+fmt(a.totals.actual_return,5)+'</th></tr></tbody></table>';draw('actual',[{values:a.records.map(x=>x.actual)},{values:a.records.map(x=>x.predicted)}]);let roll=result.rolling,names=['MKT-RF','SMB','HML','RMW','CMA'].slice(0,(result.model==='CAPM'?1:result.model==='FF3'?3:5));$('rollingLegend').textContent='Rolling coefficients by factor: '+names.join(', ')+'. Estimates use data available within each trailing window.';if(roll.length)draw('rolling',names.map((name,j)=>({name,values:roll.map(x=>x.coefficients[j+1])})));}
$('calculate').onclick=async()=>{try{$('builderError').textContent='Calculating…';let selected=[...root.querySelectorAll('.holding input:checked')];let holdings=selected.map(x=>+x.dataset.index),weights=selected.map(x=>+x.closest('.holding').querySelector('input[type=number]').value);if(!holdings.length||weights.some(x=>!Number.isFinite(x))||Math.abs(weights.reduce((a,b)=>a+b,0)-1)>1e-10)throw Error('Weights must be valid numbers summing to 1.');let d=await api('/api/research',{holdings,weights,policy:$('policy').value,model:$('model').value});$('builderError').textContent='Research calculated.';show(d)}catch(e){$('builderError').textContent=e.message}};
$('compare').onclick=async()=>{try{$('builderError').textContent='Comparing configurations…';let selected=[...root.querySelectorAll('.holding input:checked')],holdings=selected.map(x=>+x.dataset.index),weights=selected.map(x=>+x.closest('.holding').querySelector('input[type=number]').value);if(!holdings.length||weights.some(x=>!Number.isFinite(x))||Math.abs(weights.reduce((a,b)=>a+b,0)-1)>1e-10)throw Error('Weights must be valid numbers summing to 1.');let d=await api('/api/compare',{holdings,weights,model:$('model').value});$('comparison').innerHTML='<table><thead><tr><th>Policy</th><th>Cumulative return</th><th>Annualized volatility</th><th>Maximum drawdown</th></tr></thead><tbody>'+d.configurations.map(x=>'<tr><td>'+x.policy+'</td><td>'+pct(x.cumulative_return)+'</td><td>'+pct(x.annualized_volatility)+'</td><td>'+pct(x.max_drawdown)+'</td></tr>').join('')+'</tbody></table>';$('builderError').textContent='Comparison complete.'}catch(e){$('builderError').textContent=e.message}};
$('equal').onclick=()=>{let rows=[...root.querySelectorAll('.holding')].filter(x=>x.querySelector('input[type=checkbox]').checked),v=rows.length?1/rows.length:0;rows.forEach(x=>x.querySelector('input[type=number]').value=v.toString());updateSum()};function updateSum(){let s=[...root.querySelectorAll('.holding input[type=checkbox]:checked')].map(x=>+x.closest('.holding').querySelector('input[type=number]').value).reduce((a,b)=>a+b,0);$('sum').textContent='Selected weight sum: '+(s*100).toFixed(3)+'%'}
function histogram(id,values){const c=$(id),dpr=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;c.width=w*dpr;c.height=h*dpr;let x=c.getContext('2d');x.scale(dpr,dpr);x.clearRect(0,0,w,h);if(!values.length)return;let lo=Math.min(...values),hi=Math.max(...values);if(lo===hi){lo--;hi++}let bins=Array(40).fill(0);values.forEach(v=>bins[Math.min(39,Math.floor((v-lo)/(hi-lo)*40))]++);let max=Math.max(...bins),bw=(w-55)/40;x.fillStyle='#325bd6';bins.forEach((v,i)=>x.fillRect(44+i*bw,h-24-v/max*(h-42),Math.max(1,bw-2),v/max*(h-42)));x.fillStyle='#70757a';x.font='10px sans-serif';x.fillText(fmt(lo,2),8,h-7);x.fillText(fmt(hi,2),w-48,h-7)}
$('simulate').onclick=async()=>{try{$('simulate').disabled=true;$('mcError').dataset.state='running';$('mcError').textContent='Running C++ engine…';if(['s0','mu','sigma','horizon','simulations','seed','steps'].some(k=>$(k).value.trim()===''))throw Error('Complete all simulation parameters.');let d=await api('/api/monte-carlo',Object.fromEntries(['s0','mu','sigma','horizon','simulations','seed','steps'].map(k=>[({'s0':'initial_price','mu':'drift','sigma':'volatility','horizon':'horizon','simulations':'simulations','seed':'seed','steps':'steps'})[k],+$(k).value])));$('mcError').dataset.state='complete';$('mcError').textContent=`C++ run complete · seed ${d.seed}`;$('mcMetrics').innerHTML=[['Mean',fmt(d.mean,2)],['Theoretical mean',fmt(d.theoretical_mean,2)],['Median',fmt(d.median,2)],['5–95 percentile',fmt(d.p05,2)+' – '+fmt(d.p95,2)]].map(x=>'<div class="metric"><small>'+x[0]+'</small><strong>'+x[1]+'</strong></div>').join('');showSimulation(d)}catch(e){$('mcError').dataset.state='error';$('mcError').textContent=e.message}finally{$('simulate').disabled=false}};
async function start(){try{let d=await api('/api/assets');if(!d.history_available||!d.factor_history_available)$('builderError').textContent='Some historical snapshots are unavailable. Monte Carlo is independent of market data.';$('connection').textContent=`${d.source} · ${d.observations.toLocaleString()} portfolio dates`;$('holdings').innerHTML=d.assets.map((a,i)=>`<label class="holding"><span><input type="checkbox" data-index="${i}" ${i===24?'checked':''}> ${a}</span><input aria-label="weight ${a}" type="number" min="0" max="1" step=".01" value="${i===24?'1':'0'}"></label>`).join('');root.querySelectorAll('.holding input').forEach(x=>x.onchange=updateSum);updateSum();if(d.history_available !== false && d.factor_history_available !== false && !root.host)$('calculate').click()}catch(e){$('connection').textContent='Server error · '+e.message}}
const baseShow=show;show=function(result){baseShow(result);$('configuration').textContent=result.model+' · '+result.risk.assets.map((name,i)=>name+' '+pct(result.weights[i])).join(', ')+' · '+result.policy+' · '+result.dates[0]+' to '+result.dates.at(-1);let b=result.risk.backtest;if(b){let dates=b.breach_dates;$('backtest').innerHTML=`Prior-only ${b.window}-observation window; ${b.evaluation_observations} evaluations<br>Breaches: ${b.breach_count}; observed ${pct(b.observed_breach_rate)} vs expected ${pct(b.expected_breach_rate)}<br>First breach dates: ${dates.join(', ')||'none'}${b.breach_count>dates.length?` · ${b.breach_count-dates.length} more dates in result data`:''}`}};
const optimizerNav=document.createElement('button');optimizerNav.textContent='Portfolio Optimization';optimizerNav.dataset.page='optimizer';$('nav').appendChild(optimizerNav);
const optimizer=document.createElement('section');optimizer.id='optimizer';optimizer.className='page';optimizer.innerHTML=`<h1>Portfolio optimization</h1><p class="desc">Uses the selected holdings in Portfolio Builder. Fit the first 70% of matched observations and evaluate the remaining 30%.</p><div class="toolbar"><div class="field"><label>Objective</label><select id="optMethod"><option value="minimum_variance">Minimum variance</option><option value="mean_variance">Mean variance</option><option value="target_return">Target return</option><option value="maximum_sharpe">Maximum Sharpe</option></select></div><div class="field"><label>Risk aversion</label><input id="optAversion" type="number" value="1" step="0.1"></div><div class="field"><label>Annual target return</label><input id="optTarget" type="number" value="0.1" step="0.01"></div><div class="field"><label>Annual risk-free rate</label><input id="optRf" type="number" value="0" step="0.01"></div><button class="action" id="optRun">Optimize portfolio</button><span class="error" id="optError"></span></div><div class="panel"><h2>Bounds in selected asset order</h2><p class="hint">Comma-separated decimal weights. Leave blank for 0 minimum and 1 maximum.</p><div class="field"><label>Minimum weights</label><input id="optMin" type="text"></div><div class="field"><label>Maximum weights</label><input id="optMax" type="text"></div></div><div class="grid"><div class="panel"><h2>Allocation and estimates</h2><div id="optResults"></div></div><div class="panel"><h2>Chronological holdout</h2><div id="optHoldout"></div></div><div class="panel wide"><h2>Efficient frontier</h2><p class="hint">Annualized expected return by increasing target; failed solutions are omitted.</p><canvas class="chart" id="optFrontier"></canvas><div id="optFrontierStatus" class="hint"></div></div></div>`;root.querySelector('main').appendChild(optimizer);
$('optRun').onclick=async()=>{try{$('optError').textContent='Optimizing…';let holdings=[...root.querySelectorAll('.holding input:checked')].map(x=>+x.dataset.index),parse=id=>$(id).value.trim()?$(id).value.split(',').map(x=>Number(x.trim())):null;let d=await api('/api/optimize',{holdings,method:$('optMethod').value,minimum:parse('optMin'),maximum:parse('optMax'),risk_aversion:+$('optAversion').value,target:+$('optTarget').value,risk_free_rate:+$('optRf').value});let o=d.optimization;$('optResults').innerHTML=`Expected annual return: ${pct(o.expected_return)}<br>Annual volatility: ${pct(o.annualized_volatility)}<br>Sharpe: ${fmt(o.sharpe_ratio,3)}<br>Solver: ${escapeText(o.message)}<br>`+o.weights.map(w=>w[0]+': '+pct(w[1])).join('<br>');$('optHoldout').innerHTML=`Training: ${d.training.join(' to ')}<br>Holdout: ${d.holdout.join(' to ')}<br>Compounded return: ${pct(d.holdout_cumulative_return)}<br>Annualized volatility: ${pct(d.holdout_volatility)}<br>Maximum drawdown: ${pct(d.holdout_drawdown)}`;let good=d.frontier.filter(x=>x.success);draw('optFrontier',[{values:good.map(x=>x.expected_return)}]);$('optFrontierStatus').textContent=`${good.length} of ${d.frontier.length} frontier solutions converged; gaps represent failed targets. Annualized volatility: ${good.map(x=>pct(x.annualized_volatility)).join(', ')}`;$('optError').textContent='Optimization complete.'}catch(e){$('optError').textContent=e.message;$('optResults').textContent='';$('optHoldout').textContent='';$('optComparison').textContent='';holdoutCopy.textContent='Run Portfolio Optimization to populate the chronological benchmark comparison.';$('optFrontierStatus').textContent='';frontierResult=null;let c=$('optFrontier');c.getContext('2d').clearRect(0,0,c.width,c.height);c.title=''}};
const customBox=document.createElement('div');customBox.className='panel';customBox.innerHTML='<h2>Holdout portfolio comparison</h2><p class="hint">Custom weights in selected asset order; blank uses equal weights. Annual return is arithmetic; Sharpe uses the annual risk-free rate above.</p><div class="field"><label>Custom weights</label><input id="optCustom" type="text" placeholder="e.g. 0.5, 0.5"></div><div class="tablewrap" id="optComparison"></div>';optimizer.appendChild(customBox);
const baseApi=api;api=async function(path,data){if(path!='/api/optimize')return baseApi(path,data);let value=$('optCustom').value.trim();if(value){data.custom_weights=value.split(',').map(x=>{if(!x.trim())throw Error('Enter a number for every custom weight.');return Number(x.trim())})}let result=await baseApi(path,data);renderFrontier(result);let c=result.comparisons;$('optComparison').innerHTML='<table><thead><tr><th>Portfolio</th><th>Annual return</th><th>Annual volatility</th><th>Sharpe</th><th>Cumulative</th><th>Drawdown</th><th>Weights</th></tr></thead><tbody>'+Object.entries(c).map(([name,v])=>'<tr><td>'+name+'</td><td>'+pct(v.annual_return)+'</td><td>'+pct(v.annualized_volatility)+'</td><td>'+fmt(v.sharpe_ratio,3)+'</td><td>'+pct(v.cumulative_return)+'</td><td>'+pct(v.maximum_drawdown)+'</td><td>'+v.weights.map(w=>w[0]+': '+pct(w[1])).join(', ')+'</td></tr>').join('')+'</tbody></table>';holdoutCopy.replaceChildren($('optComparison').cloneNode(true));holdoutCopy.firstChild.removeAttribute('id');return result};
function renderFrontier(d){frontierResult=d;let c=$('optFrontier'),ctx=c.getContext('2d'),ratio=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;c.width=w*ratio;c.height=h*ratio;ctx.scale(ratio,ratio);let valid=d.frontier.filter(p=>p.success),markers=[['Minimum variance',d.minimum_variance,'#0d8874'],['Maximum Sharpe',d.maximum_sharpe,'#d08828'],['Selected',d.optimization,'#bd4b45']].filter(x=>x[1]&&x[1].success),all=[...valid,...markers.map(x=>x[1])];if(!all.length)return;let xs=all.map(p=>p.annualized_volatility),ys=all.map(p=>p.expected_return),xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);if(xmin===xmax){xmin-=.01;xmax+=.01}if(ymin===ymax){ymin-=.01;ymax+=.01}let xy=p=>[65+(p.annualized_volatility-xmin)/(xmax-xmin)*(w-85),20+(ymax-p.expected_return)/(ymax-ymin)*(h-65)];ctx.strokeStyle='#325bd6';ctx.beginPath();let connected=false;d.frontier.forEach(p=>{if(!p.success){connected=false;return}let [x,y]=xy(p);connected?ctx.lineTo(x,y):ctx.moveTo(x,y);connected=true});ctx.stroke();ctx.fillStyle='#70757a';ctx.font='11px sans-serif';ctx.fillText('Annualized volatility (%) →',w/2-70,h-5);ctx.fillText('Expected return (%)',4,12);ctx.fillText(pct(xmin),55,h-27);ctx.fillText(pct(xmax),w-60,h-27);ctx.fillText(pct(ymax),4,30);ctx.fillText(pct(ymin),4,h-45);let points=valid.map(p=>['Frontier',p,'#325bd6']).concat(markers);points.forEach(([name,p,color])=>{let [x,y]=xy(p);ctx.beginPath();ctx.fillStyle=color;ctx.arc(x,y,name==='Frontier'?3:6,0,2*Math.PI);ctx.fill()});c.onmousemove=e=>{let rect=c.getBoundingClientRect(),x=e.clientX-rect.left,y=e.clientY-rect.top,near=[...points].reverse().filter(q=>{let [a,b]=xy(q[1]);return Math.hypot(a-x,b-y)<10});c.title=near.map(q=>q[0]+' · return '+pct(q[1].expected_return)+' · volatility '+pct(q[1].annualized_volatility)+' · '+q[1].weights.map(v=>v[0]+': '+pct(v[1])).join(', ')).join('\n')};}
const standardDraw=draw;draw=function(id,series){if(id!=='optFrontier')standardDraw(id,series)};
$('optFrontier').previousElementSibling.textContent='Annual expected return versus annual volatility. Blue: frontier; teal: minimum variance; amber: maximum Sharpe; red: selected portfolio. Hover over a point for allocations.';

const backtestNav = document.createElement('button');
backtestNav.textContent = 'Backtesting';
backtestNav.dataset.page = 'backtesting';
$('nav').append(backtestNav);
const backtesting = document.createElement('section');
backtesting.className = 'page';
backtesting.id = 'backtesting';
backtesting.innerHTML = '<h1>Backtesting</h1><p class="desc">Prior-only VaR coverage and chronological optimization holdout. Historical results do not establish future performance.</p>';
root.querySelector('main').append(backtesting);
backtesting.append($('backtest').closest('.panel'));
const holdoutCopy = document.createElement('div');
holdoutCopy.className = 'panel tablewrap';
holdoutCopy.textContent = 'Run Portfolio Optimization to populate the chronological benchmark comparison.';
backtesting.append(holdoutCopy);

function escapeText(value) {
  const node = document.createElement('span');
  node.textContent = value;
  return node.innerHTML;
}

const pathChoice = document.createElement('select');
pathChoice.setAttribute('aria-label', 'Sample path');
const readout = document.createElement('output');
readout.className = 'path-readout';
readout.setAttribute('aria-live', 'polite');
const stepChoice = document.createElement('input');
stepChoice.type = 'range';
stepChoice.min = '0';
stepChoice.value = '0';
stepChoice.setAttribute('aria-label', 'Simulation step');
const controls = document.createElement('div');
controls.className = 'toolbar';
controls.append(pathChoice, stepChoice, readout);
$('paths').after(controls);
controls.hidden = true;
$('paths').setAttribute('aria-label', 'Simulated price by step');
$('terminal').setAttribute('aria-label', 'Terminal value distribution');

function updatePath(step) {
  if (!monteResult) return;
  const path = monteResult.paths[Number(pathChoice.value) || 0];
  readout.textContent = 'Path ' + ((Number(pathChoice.value) || 0) + 1) + ' · Step ' + step + ' · Value ' + fmt(path[step]);
}

function showSimulation(result) {
  monteResult = result;
  pathChoice.replaceChildren(new Option('All sample paths', ''), ...result.paths.map((_, i) => new Option('Path ' + (i + 1), i)));
  controls.hidden = false;
  stepChoice.max = String(result.steps);
  stepChoice.value = '0';
  updatePath(0);
  redrawMonte();
}

function redrawMonte() {
  if (!monteResult) return;
  const paths = pathChoice.value === '' ? monteResult.paths : [monteResult.paths[Number(pathChoice.value)]];
  draw('paths', paths.map(values => ({values})));
  histogram('terminal', monteResult.terminals);
}

pathChoice.onchange = () => { redrawMonte(); updatePath(Number(stepChoice.value)); };
stepChoice.oninput = () => updatePath(Number(stepChoice.value));
$('paths').onpointermove = event => {
  if (!monteResult) return;
  const fraction = (event.offsetX - 48) / Math.max(1, $('paths').clientWidth - 60);
  const step = Math.max(0, Math.min(monteResult.steps, Math.round(fraction * monteResult.steps)));
  stepChoice.value = String(step);
  updatePath(step);
};

function redraw() {
  for (const [id, series] of charts) draw(id, series);
  if (frontierResult) renderFrontier(frontierResult);
  if (monteResult) histogram('terminal', monteResult.terminals);
}

const observer = new ResizeObserver(redraw);
observer.observe(root.host || root.querySelector('main'));
signal.addEventListener('abort', () => observer.disconnect(), {once:true});
start();
return {select};
}
