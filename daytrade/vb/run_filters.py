exec(open('/tmp/vb/bt.py').read())
rows=[]
for nm,kw in [('기본(추세O, 2~15%)',dict(use_trend=True,lo=0.02,hi=0.15)),('추세필터 없음',dict(use_trend=False,lo=0.02,hi=0.15)),('변동폭 필터 없음',dict(use_trend=True,lo=None,hi=None))]:
    tgt=O+0.5*R1
    m=base&(R1>0)&(tgt<pc*1.3)
    if kw['use_trend']: m&=trend
    if kw['lo']: m&=(rpct>=kw['lo'])&(rpct<kw['hi'])
    hit=(m&(H>=tgt)).loc['2010':]
    net=((C*(1-slip)*(1-fee-tax.values[:,None]))/(tgt*(1+slip)*(1+fee))-1).loc['2010':].where(hit).stack().dropna()
    g=(C/tgt-1).loc['2010':].where(hit).stack().dropna()
    y=net.groupby(net.index.get_level_values(0).year).mean()
    rows.append(dict(조건=nm,gross=g.mean(),net=net.mean(),win=(net>0).mean(),plus_years=int((y>0).sum())))
    print(rows[-1])
