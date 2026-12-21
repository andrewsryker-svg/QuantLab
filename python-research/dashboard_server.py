#!/usr/bin/env python3
"""Local QuantLab research application using the existing standard-library APIs."""
from __future__ import annotations
import json, subprocess, os
import math
from datetime import date
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from zipfile import BadZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'python-research'))
from analyze_market_returns import parse_daily_portfolio_archive
from factor_regression import parse_daily_five_factor_archive
from portfolio import AssetReturns, Portfolio, portfolio_returns, align_returns, _number
from portfolio_statistics import asset_statistics, realized_volatility, maximum_drawdown, risk_contributions
from portfolio_tail_risk import historical_tail_risk, gaussian_tail_risk, historical_var_backtest
from portfolio_attribution import factor_attribution
from run_factor_models import PORTFOLIO_ARCHIVE, FF5_ARCHIVE

INDEX=ROOT/'python-research'/'dashboard.html'
LABELS=[f'{size} / {value}' for size in ('Small','2','3','4','Big') for value in ('Low','2','3','4','High')]

@lru_cache(maxsize=2)
def observations(path):
    parser = parse_daily_portfolio_archive if path.name == PORTFOLIO_ARCHIVE.name else parse_daily_five_factor_archive
    return parser(path)[0]

def snapshot(default):
    folder = os.environ.get("QUANTLAB_MARKET_DATA_DIR")
    return Path(folder) / default.name if folder else default

def selected_portfolios(p):
    start = date.fromisoformat(p['start_date']) if p.get('start_date') else date.min
    end = date.fromisoformat(p['end_date']) if p.get('end_date') else date.max
    if start > end:
        raise ValueError('Start date must precede end date.')
    rows = observations(snapshot(PORTFOLIO_ARCHIVE))
    rows = [(day, row) for day, row in rows if start <= day <= end]
    limit = p.get('_max_observations')
    if limit is not None and len(rows) > limit:
        raise ValueError(f'Selected history exceeds {limit} observations. Choose a shorter date range or run locally.')
    return rows

def assets_metadata():
    portfolios, factors = snapshot(PORTFOLIO_ARCHIVE), snapshot(FF5_ARCHIVE)
    return {"assets": LABELS, "source": "Kenneth R. French Data Library",
            "observations": len(observations(portfolios)) if portfolios.is_file() else 0,
            "history_available": portfolios.is_file(),
            "factor_history_available": factors.is_file()}

class SimulationEngineError(RuntimeError):
    """The executable or its output was unavailable."""

def json_fallback(value):
    if hasattr(value,'isoformat'): return value.isoformat()
    raise TypeError(f'Object of type {type(value).__name__} is not JSON serializable')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def respond(self,code,obj,ctype='application/json'):
        data=obj if isinstance(obj,bytes) else json.dumps(obj,allow_nan=False,default=json_fallback).encode()
        self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path=='/': return self.respond(200,INDEX.read_bytes(),'text/html; charset=utf-8')
        if self.path=='/api/assets':
            try:
                return self.respond(200,assets_metadata())
            except (OSError, BadZipFile, ValueError):
                return self.respond(503,{'error':'Could not read the market data snapshot.'})
        files = {'/quantitative.css': 'text/css', '/quantitative.mjs': 'text/javascript',
                 '/quantitative-local.mjs': 'text/javascript'}
        if self.path in files:
            return self.respond(200, (INDEX.parent / self.path[1:]).read_bytes(), files[self.path])
        self.respond(404,{'error':'Not found'})
    def do_POST(self):
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size>20000: raise ValueError('Request too large')
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict): raise ValueError('Request body must be a JSON object.')
            if self.path=='/api/research': return self.respond(200,research(payload))
            if self.path=='/api/compare': return self.respond(200,compare_rebalancing(payload))
            if self.path=='/api/optimize': return self.respond(200,optimize_dashboard(payload))
            if self.path=='/api/monte-carlo': return self.respond(200,monte_carlo(payload))
            self.respond(404,{'error':'Not found'})
        except (OSError, BadZipFile):
            self.respond(503,{'error':'A required local research file is missing or unreadable.'})
        except (ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError) as exc: self.respond(400,{'error':str(exc)})

def iso_result(value):
    result=dict(value.__dict__)
    for key,item in list(result.items()):
        if hasattr(item,'isoformat'): result[key]=item.isoformat()
        elif isinstance(item,tuple) and item and hasattr(item[0],'isoformat'): result[key]=[x.isoformat() for x in item]
    return result

def build_portfolio(p,policy=None):
    chosen=p.get('holdings',[]);weights=p.get('weights',[]);policy=p.get('policy','daily') if policy is None else policy
    if not chosen or len(chosen)!=len(weights) or len(chosen)>25: raise ValueError('Select assets and enter one weight for each.')
    if any(not isinstance(i,int) or isinstance(i,bool) or i<0 or i>=len(LABELS) for i in chosen):
        raise ValueError('Asset selections must be valid portfolio identifiers.')
    if len(set(chosen))!=len(chosen): raise ValueError('Each selected portfolio may appear only once.')
    if policy not in ('daily','buy_and_hold'): raise ValueError('Policy must be daily or buy_and_hold.')
    portfolios = selected_portfolios(p)
    assets=[AssetReturns(LABELS[i],[(d,r[i]) for d,r in portfolios]) for i in chosen]
    portfolio=portfolio_returns(Portfolio(list(zip([LABELS[i] for i in chosen],weights)),policy),assets)
    return portfolio,assets,weights

def research(p):
    model=p.get('model','FF3');policy=p.get('policy','daily')
    if model not in ('CAPM','FF3','FF5'): raise ValueError('Model must be CAPM, FF3, or FF5.')
    portfolio,assets,weights=build_portfolio(p,policy)
    stats=asset_statistics(align_returns(assets))
    vol=realized_volatility(portfolio)
    draw=maximum_drawdown(zip(portfolio.dates,portfolio.returns))
    risk={'volatility_daily':vol.daily,'volatility_annualized':vol.annualized,'max_drawdown':draw.maximum_drawdown,
          'drawdown_peak':draw.peak_date.isoformat() if draw.peak_date else None,'drawdown_trough':draw.trough_date.isoformat() if draw.trough_date else None,
          'historical_95':iso_result(historical_tail_risk(portfolio,.95)),'gaussian_95':iso_result(gaussian_tail_risk(portfolio,.95)),
          'historical_99':iso_result(historical_tail_risk(portfolio,.99)),'gaussian_99':iso_result(gaussian_tail_risk(portfolio,.99)),
          'covariance':stats.covariance,'correlation':stats.correlation,'assets':stats.assets}
    contributions=risk_contributions(stats,list(zip(stats.assets,weights)))
    risk['contributions']={'marginal':contributions.marginal,'component':contributions.component,'percentage':contributions.percentage}
    window=min(252,len(portfolio.returns)-1)
    risk['backtest']=iso_result(historical_var_backtest(portfolio,window=window,confidence_level=.95)) if window>=2 else None
    model={'CAPM':'CAPM','FF3':'FF3','FF5':'FF5'}.get(model)
    factors = observations(snapshot(FF5_ARCHIVE))
    attribution=factor_attribution(portfolio,factors,model=model,training_fraction=.7)
    return {'dates':[d.isoformat() for d in portfolio.dates], 'returns':portfolio.returns,'weights':weights,'policy':policy,
            'risk':risk,'model':model,'factor_fit':{'r_squared':attribution.fit.r_squared,'adjusted_r_squared':attribution.fit.adjusted_r_squared,
            'coefficients':[e.__dict__ for e in attribution.fit.estimates]},
            'attribution':{'mode':attribution.mode,'training':[attribution.estimation_start.isoformat(),attribution.estimation_end.isoformat()],
            'evaluation':[attribution.evaluation_start.isoformat(),attribution.evaluation_end.isoformat()],
            'totals':{'actual_return':attribution.totals.actual_return,'risk_free':attribution.totals.risk_free,
            'alpha':attribution.totals.alpha,'factors':attribution.totals.factors,'residual':attribution.totals.residual,
            'reconciliation_error':attribution.totals.reconciliation_error},
            'records':[{'date':r.day.isoformat(),'actual':r.actual_return,'predicted':r.predicted_return,'rf':r.risk_free,'alpha':r.alpha,'factors':r.factors,'residual':r.residual} for r in attribution.records[::max(1,len(attribution.records)//500)]]},
            'rolling':rolling(portfolio,model,factors,max_windows=p.get('_max_rolling_windows'))}

def compare_rebalancing(p):
    """Compare target-weight daily rebalancing with buy-and-hold drift."""
    reports=[]
    for policy in ('daily','buy_and_hold'):
        portfolio,_,_=build_portfolio(p,policy)
        volatility=realized_volatility(portfolio)
        drawdown=maximum_drawdown(zip(portfolio.dates,portfolio.returns))
        reports.append({'policy':policy,'annualized_volatility':volatility.annualized,
                        'max_drawdown':drawdown.maximum_drawdown,
                        'cumulative_return':math.prod(1.0+x for x in portfolio.returns)-1.0})
    return {'configurations':reports}

def optimize_dashboard(p):
    from dataclasses import asdict
    from portfolio_optimization import evaluate_holdout, efficient_frontier, minimum_variance, maximum_sharpe, compare_holdout
    chosen=p.get('holdings',[])
    if not isinstance(chosen,list) or not chosen or any(not isinstance(i,int) or isinstance(i,bool) or i<0 or i>=len(LABELS) for i in chosen) or len(set(chosen))!=len(chosen):
        raise ValueError('Select unique valid assets.')
    portfolios = selected_portfolios(p)
    assets=[AssetReturns(LABELS[i],[(d,row[i]) for d,row in portfolios]) for i in chosen]
    method=p.get('method','minimum_variance')
    bounds={'minimum':p.get('minimum'), 'maximum':p.get('maximum')}
    options=dict(bounds)
    if method=='mean_variance': options['risk_aversion']=p.get('risk_aversion',1.0)
    if method=='target_return': options['target']=p.get('target')
    if method=='maximum_sharpe': options['risk_free_rate']=p.get('risk_free_rate',0.0)
    report=evaluate_holdout(assets, training_fraction=p.get('training_fraction',.7), method=method, **options)
    frontier=efficient_frontier(report.estimates, points=p.get('frontier_points',8), **bounds)
    rf=p.get('risk_free_rate',0.0)
    rf=_number(rf,'risk_free_rate')
    def serial_result(item):
        data=asdict(item)
        if not item.success:
            for key in ('expected_return','annualized_volatility','variance','sharpe_ratio'):
                data[key]=None
        else:
            data['sharpe_ratio']=(item.expected_return-rf)/item.annualized_volatility if item.annualized_volatility else None
        return data
    gmv=minimum_variance(report.estimates, **bounds)
    try:
        sharpe=maximum_sharpe(report.estimates, risk_free_rate=rf, **bounds)
        sharpe=serial_result(sharpe) if sharpe.success else None
    except ValueError:
        sharpe=None
    custom=p.get('custom_weights')
    if custom is None: custom=[1/len(chosen)]*len(chosen)
    if not isinstance(custom,list) or len(custom)!=len(chosen): raise ValueError('Custom weights must match selected assets.')
    names=report.estimates.statistics.assets
    comparisons={}
    for name,weights in [('optimized',report.optimization.weights),('equal',tuple(zip(names,[1/len(names)]*len(names)))),('custom',tuple(zip(names,custom)))]:
        comparisons[name]=compare_holdout(assets, weights, report.holdout_start, rf)
    return {'optimization':serial_result(report.optimization),
            'training':[report.training_start.isoformat(),report.training_end.isoformat()],
            'holdout':[report.holdout_start.isoformat(),report.holdout_end.isoformat()],
            'holdout_cumulative_return':report.cumulative_return,
            'holdout_volatility':report.annualized_volatility,'holdout_drawdown':report.maximum_drawdown,
            'frontier':[serial_result(item) for item in frontier], 'minimum_variance':serial_result(gmv),
            'maximum_sharpe':sharpe, 'comparisons':comparisons}

def rolling(portfolio,model,factors=None,*,max_windows=None):
    from factor_regression import rolling_window_analysis
    lookup={f.day:f for f in (factors if factors is not None else observations(snapshot(FF5_ARCHIVE)))}
    days=[];ys=[];xs=[];count={'CAPM':1,'FF3':3,'FF5':5}[model]
    for o in portfolio.observations:
        f=lookup.get(o.day)
        if f: days.append(o.day);ys.append(o.portfolio_return-f.risk_free);xs.append([f.market_excess,f.smb,f.hml,f.rmw,f.cma][:count])
    win=min(1260,len(days)-2)
    if win<count+2:return []
    if max_windows is not None and len(range(win,len(days),max(1,win//5))) > max_windows:
        raise ValueError(f'Rolling regression exceeds {max_windows} windows. Choose a shorter date range or run locally.')
    res=rolling_window_analysis(days,ys,xs,window=win,predictor_names=('MKT-RF','SMB','HML','RMW','CMA')[:count],step=max(1,win//5))
    return [{'date':x['forecast_date'].isoformat(),'coefficients':[e.value for e in x['estimates']]} for x in res['records']]

def monte_carlo(p):
    initial=_number(p.get('initial_price',100),'initial_price')
    drift=_number(p.get('drift',.05),'drift')
    volatility=_number(p.get('volatility',.2),'volatility')
    horizon=_number(p.get('horizon',1),'horizon')
    if initial<=0 or volatility<0 or horizon<=0: raise ValueError('initial_price and horizon must be positive; volatility must be nonnegative.')
    simulations=p.get('simulations',2000);seed=p.get('seed',42);steps=p.get('steps',63)
    for label,value,low,high in (('simulations',simulations,1,20000),('seed',seed,0,9007199254740991),('steps',steps,1,252)):
        if not isinstance(value,int) or isinstance(value,bool) or not low<=value<=high:
            raise ValueError(f'{label} must be an integer from {low} through {high}.')
    exe=Path(os.environ.get('QUANTLAB_ENGINE', ROOT/'build'/'quantlab'))
    if not exe.exists(): raise SimulationEngineError('C++ engine not built. Run cmake -S . -B build && cmake --build build.')
    args=[str(exe),'--dashboard-json',str(initial),str(drift),str(volatility),str(horizon),str(simulations),str(seed),str(steps)]
    result=subprocess.run(args,capture_output=True,text=True,timeout=45,check=False)
    if result.returncode: raise SimulationEngineError('C++ simulation failed')
    try:
        return json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise SimulationEngineError('C++ engine returned invalid simulation results') from None

if __name__=='__main__':
    port=int(os.environ.get('QUANTLAB_PORT','8765'))
    print(f'QuantLab dashboard at http://127.0.0.1:{port}')
    ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
