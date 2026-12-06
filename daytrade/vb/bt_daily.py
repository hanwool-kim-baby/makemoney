import pandas as pd, numpy as np, sys, itertools
P=pd.read_pickle('/tmp/vb/panel.pkl')
O,H,L,C,A,V=(P[k] for k in ['Open','High','Low','Close','Amount','Volume'])
C=C.where(C>0); O=O.where(O>0)
pc=C.shift(1)
isc=np.array([c.endswith('0') for c in C.columns])
TAX=[("2009-01-01",0.003),("2019-06-03",0.0025),("2021-01-01",0.0023),("2023-01-01",0.0020),("2024-01-01",0.0018),("2025-01-01",0.0015),("2026-01-01",0.0020)]
tax=pd.Series(0.003,index=C.index)
for d0,v in TAX: tax[tax.index>=d0]=v
fee,slip=0.00015,0.001
rng=(H-L); R1=rng.shift(1); R5=rng.rolling(5).mean().shift(1)
ma5=C.rolling(5).mean().shift(1)
hot=((C/C.shift(5))>=1.6)|((C/C.shift(15))>=2.0)
hot=hot.astype(float).rolling(10,min_periods=1).max().shift(1).fillna(0).astype(bool)
base=(pc>=1000)&(pc<=300000)&(V.shift(1)>0)&~P['Bad'].shift(1,fill_value=False)&~P['Bad']&(O>0)
base&=((O/pc)>=0.7)&((O/pc)<=1.3)&~hot
base.loc[:,~isc]=False
trend=pc>ma5
rpct=R1/pc
def daily(k,rdef,lo,hi,use_trend=True,order='random',seeds=5,start='2010-01-01'):
    R=R1 if rdef=='1' else R5
    tgt=O+k*R
    m=base&(R>0)&(tgt<pc*1.3)
    if use_trend: m&=trend
    if lo is not None: m&=rpct>=lo
    if hi is not None: m&=rpct<hi
    hit=m&(H>=tgt)
    ret=(C*(1-slip)*(1-fee-tax.values[:,None]))/(tgt*(1+slip)*(1+fee))-1
    ret=ret.where(hit)
    ret=ret.loc[start:]
    out=[]
    arr=ret.values; amt=A.shift(1).loc[start:].values
    for s in range(seeds if order=='random' else 1):
        rs=np.random.default_rng(s); d=np.zeros(len(arr)); n=np.zeros(len(arr))
        for i in range(len(arr)):
            idx=np.where(~np.isnan(arr[i]))[0]
            if len(idx)==0: continue
            if order=='random': pick=rs.permutation(idx)[:5]
            else: pick=idx[np.argsort(-amt[i][idx])][:5]
            d[i]=arr[i][pick].sum()*0.2; n[i]=len(pick)
        out.append(pd.DataFrame({'r':d,'n':n},index=ret.index))
    return out, ret
def stats(dr):
    eq=(1+dr.r).cumprod(); yrs=len(dr)/250
    mdd=(eq/eq.cummax()-1).min()
    y=dr.r.groupby(dr.index.year).apply(lambda x:(1+x).prod()-1)
    return dict(total=eq.iloc[-1]-1,cagr=eq.iloc[-1]**(1/yrs)-1,mdd=mdd,lossyrs=int((y<0).sum()),yrs=len(y)), y
