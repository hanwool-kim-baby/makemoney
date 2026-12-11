exec(open('/tmp/vb/bt.py').read())
rows=[]
gross_c=(1+slip)*(1+fee)
amt1=A.shift(1)
for k,rdef in itertools.product([0.3,0.5,0.7],['1','5']):
    R=R1 if rdef=='1' else R5
    tgt=O+k*R
    m=base&(R>0)&(tgt<pc*1.3)&trend&(rpct>=0.02)&(rpct<0.15)
    hit=(m&(H>=tgt)).loc['2010':]
    g=(C/tgt-1).loc['2010':].where(hit)
    net=((C*(1-slip)*(1-fee-tax.values[:,None]))/(tgt*(1+slip)*(1+fee))-1).loc['2010':].where(hit)
    a=amt1.loc['2010':].where(hit)
    for nm,mask in [('전체',hit),('전일거래대금100억↑',hit&(a>=1e10)),('500억↑',hit&(a>=5e10))]:
        gg=g.where(mask).stack().dropna(); nn=net.where(mask).stack().dropna()
        rows.append(dict(k=k,R='전일' if rdef=='1' else '5일평균',종목=nm,trades_per_day=len(nn)/len(g),gross=gg.mean(),net=nn.mean(),win=(nn>0).mean()))
        print(rows[-1],flush=True)
pd.DataFrame(rows).to_csv('/tmp/vb/run2.csv',index=False)
