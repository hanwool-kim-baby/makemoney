# 4차 비교 (임시 경로 /tmp/p_* 기준, experiments_round3 처럼 기간 폴더를 만든 뒤 실행)
import sys,os; sys.path.insert(0,'/home/user/makemoney')
from pathlib import Path
import pandas as pd
from daytrade.backtest_day import CFG, run, summary, load_market
M=load_market(Path('/tmp/market'))
periods=[('전체','20260907','20261204'),('A','20260907','20261014'),('B','20261015','20261110'),('C','20261111','20261204')]
dirs={n:Path('/tmp/p_'+lo+hi) for n,lo,hi in periods}
n90b=dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005,mkt_drop_skip=-0.01)
cfgs=[('ORB 5분','orb',dict(orb_minutes=5)),('ORB 15분','orb',dict(orb_minutes=15)),('ORB 30분','orb',dict(orb_minutes=30)),
('ORB 5분 첫봉양봉','orb',dict(orb_minutes=5,orb_green_only=True)),('ORB 15분 목표2R','orb',dict(orb_minutes=15,orb_target_r=2)),('ORB 30분 목표2R','orb',dict(orb_minutes=30,orb_target_r=2)),
('변동성돌파 k0.3','vb',dict(vb_k=0.3)),('변동성돌파 k0.5','vb',dict(vb_k=0.5)),('변동성돌파 k0.7','vb',dict(vb_k=0.7)),('변동성돌파 k0.5 시가손절','vb',dict(vb_k=0.5,vb_stop='open')),
('VWAP눌림 1분','vwap',{}),('VWAP눌림 5분','vwap',dict(bar_minutes=5)),
('EMA9/20 눌림 5분','ema',dict(bar_minutes=5)),
('90분 5분봉 최선','n90',n90b),('HA ①+②+③2','ha',dict(ha_exit_reds=2,ha_min_profit=0.01,day_max_trades=2)),
]
rows=[]
for lab,st,kw in cfgs:
    r={'조합':lab}
    for n,_,_ in periods:
        s=summary(run(dirs[n],st,{**CFG,**kw},M))
        r[n]=f"{s['return']*100:+.1f}% ({s['trades']}회, 승{s['win_rate']*100:.0f}%, MDD{s['mdd']*100:.0f}%)"
    rows.append(r); print(lab,' | '.join(r[n] for n,_,_ in periods),flush=True)
    pd.DataFrame(rows).to_csv('/tmp/exp7.csv',index=False)
