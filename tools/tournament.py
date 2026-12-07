"""Strategy tournament: every candidate x settings on the in-sample period, pick one per
family by a rule fixed in advance (>= 50 trades, best average R), then run each pick ONCE
on the out-of-sample period at $100k, $10k and $4k.

Run from the repo root:  python tools/tournament.py is   then   python tools/tournament.py oos
Results: reports/t_is.jsonl, reports/t_picks.json, reports/t_oos.jsonl
"""
import sys, json, copy, itertools
from datetime import datetime
from multiprocessing import Pool
sys.path.insert(0, 'src')
from tradebot import backtest as bt
from tradebot.bars import load_csv, resample
from tradebot.config import load, SymbolSpec

P = 'data/XAUUSD_M5.csv'   # build it with tools/m1_to_bars.py
IS, OOS = ('2024-01-01', '2025-07-01'), ('2025-07-01', '2026-12-05')
_b = {}
def bars(ltf, start, end):
    if ltf not in _b:
        m5 = load_csv(P, 0.01)
        _b[ltf] = m5 if ltf == 'M5' else resample(m5, 15)
    s, e = datetime.fromisoformat(start), datetime.fromisoformat(end)
    return [x for x in _b[ltf] if s <= x.time < e]

def cfg_for(c, balance):
    cfg = load('config.yaml')
    cfg.symbols['XAUUSD'] = SymbolSpec(contract_size=100, point=0.01, commission_per_lot_side=25,
                                      default_spread_points=40, max_spread_points=150)
    cfg = cfg.for_symbol('XAUUSD')
    cfg.starting_balance = balance
    cfg.risk.max_drawdown_pct = 99
    st, m = cfg.strategy, cfg.management
    st.name, st.params = c['name'], c.get('params', {})
    st.entry_mode = c.get('entry', 'confirm_close'); st.tp_mode = c.get('tp', 'fixed_rr')
    if c['mgmt'] == 'partial50':
        m.mode, m.be_trigger, m.partial_pct = 'breakeven_partial', 0.5, 0.5
    else:
        m.mode = 'none'
    return cfg

def run(args):
    c, period, balance = args
    cfg = cfg_for(c, balance)
    res = bt.run(bars(c['ltf'], *period), 'XAUUSD', c['htf'], c['ltf'], cfg)
    s = bt.stats(res.trades, balance)
    half = len(res.trades) // 2
    s1 = bt.stats(res.trades[:half], balance); s2 = bt.stats(res.trades[half:], balance)
    return dict(c=c, period=period, balance=balance, **{k: s.get(k) for k in
        ('trades', 'win_rate', 'avg_r', 'profit_factor', 'net_pct', 'max_drawdown_pct', 'longest_losing_streak')},
        h1=s1.get('avg_r'), h2=s2.get('avg_r'), skipped=res.skipped,
        rs=[t.r_multiple for t in res.trades])

def grid():
    out = []
    for pair, e, m, tp in itertools.product([('H1', 'M5'), ('H4', 'M15')], ['confirm_close', 'confirm_50'],
                                            ['none', 'partial50'], ['fixed_rr', 'at_least_rr']):
        out.append(dict(family='felix_liquidity', name='liquidity', htf=pair[0], ltf=pair[1], entry=e, mgmt=m, tp=tp))
    for sess, stop, m in itertools.product(['asia', 'london_orb', 'ny_orb'], ['opposite', 'mid'], ['none', 'partial50']):
        out.append(dict(family='session_breakout', name='session_breakout', htf='H1', ltf='M5', mgmt=m,
                        params=dict(session=sess, stop=stop)))
    for sess, stop, m in itertools.product(['london_orb', 'ny_orb'], ['opposite', 'mid'], ['none', 'partial50']):
        out.append(dict(family='session_breakout', name='session_breakout', htf='H1', ltf='M5', mgmt=m,
                        params=dict(session=sess, stop=stop, min_range_pct=0.05, max_range_pct=1.0)))
    for pair, n, tr, m in itertools.product([('M15', 'M5'), ('H1', 'M5'), ('H4', 'M15')], [20, 55], [True, False], ['none', 'partial50']):
        out.append(dict(family='donchian', name='donchian', htf=pair[0], ltf=pair[1], mgmt=m, params=dict(n=n, use_trend=tr)))
    for pair, m in itertools.product([('M15', 'M5'), ('H1', 'M5'), ('H4', 'M15')], ['none', 'partial50']):
        out.append(dict(family='rsi_pullback', name='rsi_pullback', htf=pair[0], ltf=pair[1], mgmt=m))
    return out

if __name__ == '__main__':
    import os
    os.makedirs('reports', exist_ok=True)
    stage = sys.argv[1]
    if stage == 'is':
        jobs = [(c, IS, 100000) for c in grid()]
        with Pool(4) as pool, open('reports/t_is.jsonl', 'w') as f:
            for r in pool.imap_unordered(run, jobs):
                f.write(json.dumps(r, default=float) + '\n'); f.flush()
    else:
        rows = [json.loads(l) for l in open('reports/t_is.jsonl')]
        picks = {}
        for r in rows:
            if (r['trades'] or 0) >= 50 and (r['family'] if 'family' in r else r['c']['family']):
                fam = r['c']['family']
                if fam not in picks or r['avg_r'] > picks[fam]['avg_r']:
                    picks[fam] = r
        json.dump({k: v['c'] for k, v in picks.items()}, open('reports/t_picks.json', 'w'), indent=1)
        jobs = [(v['c'], OOS, bal) for v in picks.values() for bal in (100000, 10000, 4000)]
        with Pool(4) as pool, open('reports/t_oos.jsonl', 'w') as f:
            for r in pool.imap_unordered(run, jobs):
                f.write(json.dumps(r, default=float) + '\n'); f.flush()
