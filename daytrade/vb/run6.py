exec(open('/tmp/vb/bt.py').read())
k=0.5; R=R5; tgt=O+k*R
m0=base&(R>0)&(tgt<pc*1.3)&trend
avg20=A.rolling(20).mean().shift(2); A1=A.shift(1)
O2=O.shift(-1)
U={'전체':m0,'A 급증':m0&(A1>=3*avg20),'거래대금 500억↑':m0&(A1>=5e10)}
for nm,m in U.items():
    hit=(m&(H>=tgt)&(O2>0)).loc['2010':'2026-11']
    for ex,px in [('당일종가',C),('다음날시가',O2)]:
        g=(px/tgt-1).loc['2010':'2026-11'].where(hit).stack().dropna()
        n=g-0.0048
        yg=g.groupby(g.index.get_level_values(0).year).mean()
        print(nm,ex,f"비용전 {g.mean()*100:.2f}% 비용후 {n.mean()*100:.2f}% 플러스해(비용후) {(yg>0.0048).sum()}/{len(yg)}",flush=True)
