"""단타 3차 비교: 개선안 조합을 기간별(전체/9~10월/10~11월/11~12월)로 실행. 사용: python -m daytrade.experiments_round3 data/minutes data/market"""
import sys,os,shutil; sys.path.insert(0,'.')
from pathlib import Path
import pandas as pd
from daytrade.backtest_day import CFG, run, summary, load_market
SRC=sys.argv[1] if len(sys.argv)>1 else 'data/minutes'
M=load_market(Path(sys.argv[2] if len(sys.argv)>2 else 'data/market'))
periods=[('전체 9/7~12/4','20260907','20261204'),('A 9/7~10/14','20260907','20261014'),('B 10/15~11/10','20261015','20261110'),('C 11/11~12/4','20261111','20261204')]
dirs={}
for n,lo,hi in periods:
    d=Path('/tmp/daytrade_p_'+lo+hi); shutil.rmtree(d,ignore_errors=True); d.mkdir()
    for x in os.listdir(SRC):
        if lo<=x<=hi: os.symlink(os.path.abspath(os.path.join(SRC,x)),d/x)
    dirs[n]=d
cfgs=[('HA 기본(1분)','ha',{}),
('HA ①음봉2','ha',dict(ha_exit_reds=2)),
('HA ②+1%전무시','ha',dict(ha_min_profit=0.01)),
('HA ①+②','ha',dict(ha_exit_reds=2,ha_min_profit=0.01)),
('HA ③하루2회','ha',dict(day_max_trades=2)),
('HA ⑤시장-1%','ha',dict(mkt_drop_skip=-0.01)),
('HA ①+②+③3+⑤','ha',dict(ha_exit_reds=2,ha_min_profit=0.01,day_max_trades=3,mkt_drop_skip=-0.01)),
('HA ①+②+③2','ha',dict(ha_exit_reds=2,ha_min_profit=0.01,day_max_trades=2)),
('90 기본(1분,-5%)','n90',{}),
('90 ③하루2회','n90',dict(day_max_trades=2)),
('90 ⑤시장-1%','n90',dict(mkt_drop_skip=-0.01)),
('90 ④5분+5봉고점','n90',dict(bar_minutes=5,n90_ref='n5')),
('90 ④+여유0.5%','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005)),
('90 ④+여유1%','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.01)),
('90 ④+여유0.5% -3%','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005,n90_drop=0.03)),
('90 ④+여유0.5% -7%','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005,n90_drop=0.07)),
('90 ④+여유0.5%+⑤','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005,mkt_drop_skip=-0.01)),
('90 ④+여유0.5%+③2','n90',dict(bar_minutes=5,n90_ref='n5',n90_stop_buf=0.005,day_max_trades=2)),
('90 ④ 3분봉+여유0.5%','n90',dict(bar_minutes=3,n90_ref='n5',n90_stop_buf=0.005)),
]
rows=[]
for lab,st,kw in cfgs:
    r={'조합':lab}
    for n,_,_ in periods:
        s=summary(run(dirs[n],st,{**CFG,**kw},M))
        r[n]=f"{s['return']*100:+.1f}% ({s['trades']}회, 승{s['win_rate']*100:.0f}%, MDD{s['mdd']*100:.0f}%)"
        if n.startswith('전체'): r['ret']=s['return']; r['pay']=s['payoff']
    rows.append(r); print(lab,' | '.join(r[n] for n,_,_ in periods),flush=True)
pd.DataFrame(rows).to_csv('round3.csv',index=False)
