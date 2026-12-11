exec(open('/tmp/vb/run7.py').read().split("for k in [0.5,1.0]")[0])
S=slice('2010','2026-11')
big=rank<=200; mkt=mk(up(kq,20))&mk(up(ks,20))
for k in [0.5,1.0,1.5]:
  for mn,f in [('두지수>20일선',big&mkt),('시장필터X',big)]:
    tgt=O+k*R5
    m=(base&(R5>0)&(tgt<pc*1.3)&trend&f&(H>=tgt)&(O2>0)).loc[S]
    e=(tgt*(1+slip)).loc[S]; rr=(R5/(tgt*(1+slip))).loc[S]
    hi=H.loc[S]/e-1; nx=O2.loc[S]*(1-slip)/e-1
    r=0.5*nx.where(hi<rr,rr-slip)+0.5*nx
    n=r.where(m).stack().dropna(); d=n.index.get_level_values(0); n=n-(2*fee+tax).reindex(d).values
    y=n.groupby(d.year).mean()
    print(k,mn,f"하루 {len(n)/len(m):.1f}건 비용후 {n.mean()*100:.2f}% 플러스해 {(y>0).sum()}/17 앞8년 {n[d.year<=2017].mean()*100:.2f}% 뒤9년 {n[d.year>=2018].mean()*100:.2f}%",flush=True)
    if k==1.5 and mn.startswith('두'): print(y.round(4).to_dict())
