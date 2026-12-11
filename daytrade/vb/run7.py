exec(open('/tmp/vb/bt.py').read())
import glob
MC=P['Marcap'].shift(1); KP=P['IsKospi']
rank=MC.rank(axis=1,ascending=False)
def idx(nm):
    d=pd.concat([pd.read_csv(f,encoding='utf-8-sig') for f in sorted(glob.glob(f'/tmp/dl/fdr_krx_data_cache/data/index/year_{nm}/*.csv')) if int(f[-8:-4])>=2009])
    d['Date']=pd.to_datetime(d.Date); return d.set_index('Date').sort_index().Close.reindex(C.index).ffill()
ks,kq=idx('ks11'),idx('kq11')
def up(s,n): return (s.shift(1)>s.rolling(n).mean().shift(1))
cost=(2*slip+2*fee+tax).loc['2010':'2026-11']
O2=O.shift(-1)
rows=[]
def test(nm,k,extra,exit_):
    tgt=O+k*R5
    m=base&(R5>0)&(tgt<pc*1.3)&trend&extra&(H>=tgt)&(O2>0)
    px=C if exit_=='종가' else O2
    g=(px/tgt-1).loc['2010':'2026-11'].where(m.loc['2010':'2026-11'])
    gs=g.stack().dropna(); dates=gs.index.get_level_values(0)
    n=gs-cost.reindex(dates).values
    y=n.groupby(dates.year).mean()
    r=dict(조건=nm,k=k,매도=exit_,하루거래=round(len(gs)/len(g),1),비용전=round(gs.mean()*100,2),비용후=round(n.mean()*100,2),플러스해=f"{(y>0).sum()}/{len(y)}",
           앞8년=round(n[dates.year<=2017].mean()*100,2),뒤9년=round(n[dates.year>=2018].mean()*100,2))
    rows.append(r); print(r,flush=True)
T=pd.DataFrame(True,index=C.index,columns=C.columns)
mk=lambda s: pd.DataFrame(np.repeat(s.values[:,None],C.shape[1],1),index=C.index,columns=C.columns)
F={'전체':T,'시총 상위 200':rank<=200,'시총 201~500':(rank>200)&(rank<=500),'시총 500위 밖':rank>500,
   '코스피':KP.shift(1,fill_value=False),'코스닥':~KP.shift(1,fill_value=False),
   '코스피지수>20일선':mk(up(ks,20)),'코스닥지수>20일선':mk(up(kq,20)),'코스닥지수<20일선':mk(~up(kq,20))}
for k in [0.5,1.0]:
    for nm,f in F.items():
        for ex in ['종가','다음날시가']:
            test(nm,k,f,ex)
pd.DataFrame(rows).to_csv('/tmp/vb/run7.csv',index=False)
