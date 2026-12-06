exec(open('/tmp/vb/run7.py').read().split("for k in [0.5,1.0]")[0])
S=slice('2010','2026-11')
big=rank<=200; mkt=mk(up(kq,20))&mk(up(ks,20))
for k in [0.5,1.0,1.5]:
  for mn,f in [('시장필터X',big),('두지수>20일선',big&mkt)]:
    tgt=O+k*R5
    m=(base&(R5>0)&(tgt<pc*1.3)&trend&f&(H>=tgt)).loc[S]
    e=(tgt*(1+slip)).loc[S]; rr=(R5/(tgt*(1+slip))).loc[S]
    hi=H.loc[S]/e-1; cl=C.loc[S]*(1-slip)/e-1
    r=0.5*cl.where(hi<rr,rr-slip)+0.5*cl
    n=r.where(m).stack().dropna(); d=n.index.get_level_values(0); n=n-(2*fee+tax).reindex(d).values
    y=n.groupby(d.year).mean()
    print(k,mn,f"하루 {len(n)/len(m):.1f}건 비용후 {n.mean()*100:.2f}% 플러스해 {(y>0).sum()}/17 변동폭/매수가 중앙 {np.nanmedian(rr.where(m).stack())*100:.1f}%",flush=True)
