exec(open('/tmp/vb/bt.py').read())
k=0.5; tgt=O+k*R5
S=slice('2010','2026-11')
m=(base&(R5>0)&(tgt<pc*1.3)&trend&(H>=tgt)).loc[S]
e=(tgt*(1+slip)).loc[S]; rr=(R5.loc[S]/e)   # 변동폭을 진입가 대비 비율로
hi=H.loc[S]/e-1; lo=L.loc[S]/e-1; cl=C.loc[S]*(1-slip)/e-1
cost=(fee*2+tax).loc[S]
idx=m.stack(); idx=idx[idx].index
def flat(df): return df.stack().reindex(idx).values
HI,LO,CL,RR=flat(hi),flat(lo),flat(cl),flat(rr)
CO=cost.reindex(idx.get_level_values(0)).values; YR=idx.get_level_values(0).year
print('변동폭/진입가 중앙값',np.nanmedian(RR))
rows=[]
for a in [0.5,1.0,1.5,2.0,None]:
    for b in [0.25,0.5,0.75,1.0,None]:
        res={}
        for pess in [True,False]:
            r=CL.copy()
            if a: tp=a*RR; up=HI>=tp; r=np.where(up,tp-slip,r)
            else: up=np.zeros_like(r,bool)
            if b: sl=-b*RR; dn=LO<=sl; r=np.where(dn,sl-slip,r)
            else: dn=np.zeros_like(r,bool)
            both=up&dn
            if a and b: r=np.where(both,(sl-slip) if pess else (tp-slip),r)
            n=r-CO; res[pess]=n
        nb=pd.Series(res[True]); y=nb.groupby(YR).mean()
        rows.append(dict(익절=f"변동폭×{a}" if a else '없음',손절=f"변동폭×{b}" if b else '없음',비관=round(np.nanmean(res[True])*100,2),낙관=round(np.nanmean(res[False])*100,2),플러스해_비관=f"{(y.values>0).sum()}/17"))
        print(rows[-1],flush=True)
pd.DataFrame(rows).to_csv('run10.csv',index=False)
