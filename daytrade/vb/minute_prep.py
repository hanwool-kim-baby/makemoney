# 1분봉 거래 결과 미리 계산: (변동폭 정의, k, 손절배수)별 후보 종목-일의 진입시각·결과
import pandas as pd, numpy as np, os, glob, itertools, pickle
exec(open('/tmp/vb/bt.py').read())   # 일봉 패널, base(제외·주가1천↑·투자경고대용), trend, R1, R5
MC=P['Marcap'].shift(1); rank=MC.rank(axis=1,ascending=False)
def idx(nm):
    d=pd.concat([pd.read_csv(f,encoding='utf-8-sig') for f in sorted(glob.glob(f'/tmp/dl/fdr_krx_data_cache/data/index/year_{nm}/*.csv')) if int(f[-8:-4])>=2024])
    d['Date']=pd.to_datetime(d.Date); s=d.set_index('Date').sort_index().Close
    return (s.shift(1)>s.rolling(20).mean().shift(1)).reindex(C.index).fillna(False)
mkt=idx('ks11')&idx('kq11')
dp=pd.read_csv('/tmp/vbm/daily_panel.csv',dtype={'Date':str,'Code':str},usecols=['Date','Code','open'])
dp['Date']=pd.to_datetime(dp.Date)
dates=sorted(dp.Date.unique()); nxt={dates[i]:dates[i+1] for i in range(len(dates)-1)}
dpo=dp.set_index(['Date','Code']).open
lst=pd.read_csv('/home/user/makemoney/daytrade/vb_top200_breakouts_v2.csv',dtype=str)
SLIP,FEE=0.001,0.00015
def taxr(d): return 0.0015 if d.year==2025 else 0.0020
mins={}
for _,r in lst.iterrows():
    p=f'/tmp/vbm/minutes/{r.Date}/{r.Code}.csv'
    if os.path.exists(p):
        b=pd.read_csv(p,dtype={'time':str})
        b=b[(b.time>='090000')&(b.time<'153000')]
        if len(b): mins[(pd.Timestamp(r.Date),r.Code)]=b[['time','open','high','low','close']].to_numpy(dtype=object)
print('minute files',len(mins))
out=[]
for (d,c),b in mins.items():
    if d not in C.index or c not in C.columns: continue
    if not (base.at[d,c] and trend.at[d,c] and rank.at[d,c]<=200): continue
    o=O.at[d,c]; pcv=pc.at[d,c]; nd=nxt.get(d)
    if nd is None or (nd,c) not in dpo.index: continue
    no=dpo[(nd,c)]
    if not no>0: continue
    sc=float(b[0,1])/o if o>0 else 1.0
    if abs(sc-1)<=0.005: sc=1.0   # 수정주가로 받은 1분봉은 일봉(실제 가격) 기준으로 되돌림
    hi=b[:,2].astype(float)/sc; lo=b[:,3].astype(float)/sc; op=b[:,1].astype(float)/sc; t=b[:,0]
    for rdef,RR in [('전일',R1),('5일평균',R5)]:
        R=RR.at[d,c]
        if not R>0: continue
        for k in [0.5,1.0,1.5]:
            tg=o+k*R
            if tg>=pcv*1.3: continue
            w=np.where(hi>=tg)[0]
            if len(w)==0: continue
            i=w[0]; ent=max(tg,op[i]) if i>0 else max(tg,op[i]); epx=ent*(1+SLIP)
            tp=ent+1.0*R
            for s in [None,0.5,0.75,1.0]:
                sl=ent-s*R if s else -1
                half=False; rr=0.0; left=1.0; stop_t=None; how='hold'
                for j in range(i+1,len(b)):
                    if s and lo[j]<=sl:
                        px=min(sl,op[j])*(1-SLIP); rr+=left*(px/epx-1); left=0; stop_t=t[j]; how='손절'; break
                    if not half and hi[j]>=tp:
                        px=max(tp,op[j])*(1-SLIP); rr+=0.5*(px/epx-1); left=0.5; half=True
                if left>0: rr+=left*(no*(1-SLIP)/epx-1)
                cost=2*FEE+ (taxr(d) if how=='손절' else (0.5*taxr(d)+0.5*taxr(nd) if half else taxr(nd)))
                out.append(dict(date=d,code=c,rdef=rdef,k=k,s=s if s else 0,entry_t=t[i],stop_t=stop_t,how=how,half=half,r=rr-cost,risk=(s if s else 1.0)*R/ent,mkt=bool(mkt.at[d])))
T=pd.DataFrame(out); T.to_pickle('/tmp/vbm/trades.pkl'); print(len(T)); print(T.groupby(['rdef','k','s']).r.agg(['count','mean']).round(4))
