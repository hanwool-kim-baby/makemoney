import pandas as pd, numpy as np, itertools
T=pd.read_pickle('/tmp/vbm/trades.pkl'); import sys; RD=sys.argv[1] if len(sys.argv)>1 else '5일평균'; T=T[T.mkt&(T.rdef==RD)].copy()
T['stop_t']=[v if isinstance(v,str) else None for v in T.stop_t]
def sim(k,s,cut,consec):
    x=T[(T.k==k)&(T.s==s)&(T.entry_t<cut)].sort_values(['date','entry_t'])
    E=1.0; eq=[]; n=0; wins=0; skipped=0
    for d,day in x.groupby('date'):
        pos=[]; events=[]; pnl=0
        for r in day.itertuples():
            t=r.entry_t
            pos=[p for p in pos if not (isinstance(p[0],str) and p[0]<=t)]
            used=sum(p[1] for p in pos)
            done=sorted(e for e in events if e[0]<=t)
            if len(pos)>=3: skipped+=1; continue
            if sum(e[1] for e in done)<=-0.02*E: skipped+=1; continue
            if consec and len(done)>=2: skipped+=1; continue   # events는 손절만 기록 → 끝난 거래 중 마지막 2개가 손절인지
            val=min(E*0.01/r.risk,0.35*E,E-used)
            if val<=0: skipped+=1; continue
            pos.append((r.stop_t if isinstance(r.stop_t,str) else None,val)); p=val*r.r; pnl+=p; n+=1; wins+=r.r>0
            if r.how=='손절': events.append((r.stop_t,p))
        E+=pnl; eq.append((d,E))
    e=pd.Series(dict(eq)); mdd=(e/e.cummax()-1).min()
    return dict(k=k,손절=s or '없음',마감=cut[:2]+'시',연속손절중단=consec,수익률=round((E-1)*100,1),MDD=round(mdd*100,1),거래=n,승률=round(wins/max(n,1)*100))
rows=[]
for k,s,cut,c in itertools.product([1.0,1.5],[0,0.75,1.0],['130000','140000','150000'],[False,True]):
    if s==0 and c: continue
    rows.append(sim(k,s,cut,c)); print(rows[-1],flush=True)
pd.DataFrame(rows).to_csv(f'/tmp/vbm/port_{RD}.csv',index=False)
