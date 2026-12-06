exec(open('/tmp/vb/bt.py').read())
k=0.5; R=R5; tgt=O+k*R
m0=base&(R>0)&(tgt<pc*1.3)&trend
avg20=A.rolling(20).mean().shift(2)   # 전전일까지 20일 평균
A1=A.shift(1); pret=pc/C.shift(2)-1
hi250=C.rolling(250,min_periods=200).max().shift(1)
gap=O/pc-1
U={
 '전체(현재 기준)':m0,
 'A 전일 거래대금 20일평균×3↑':m0&(A1>=3*avg20),
 'A+ 위 & 전일 거래대금 100억↑':m0&(A1>=3*avg20)&(A1>=1e10),
 'B 전일 +10%↑':m0&(pret>=0.10),
 'B+ 전일 +10%↑ & 100억↑':m0&(pret>=0.10)&(A1>=1e10),
 'C 전일 상한가(+29%↑)':m0&(pret>=0.29),
 'D 전일 종가 52주 신고가':m0&(pc>=hi250),
 'D+ 신고가 & 100억↑':m0&(pc>=hi250)&(A1>=1e10),
 'E 당일 시가 갭 +2~+10%':m0&(gap>=0.02)&(gap<0.10),
 'A+E 급증 & 갭 +2~10%':m0&(A1>=3*avg20)&(gap>=0.02)&(gap<0.10),
}
net_all=((C*(1-slip)*(1-fee-tax.values[:,None]))/(tgt*(1+slip)*(1+fee))-1)
g_all=C/tgt-1
rows=[]
for nm,m in U.items():
    hit=(m&(H>=tgt)).loc['2010':]
    g=g_all.loc['2010':].where(hit).stack().dropna(); n=net_all.loc['2010':].where(hit).stack().dropna()
    y=n.groupby(n.index.get_level_values(0).year).mean()
    yg=g.groupby(g.index.get_level_values(0).year).mean()
    rows.append(dict(종목군=nm,하루거래=round(len(n)/len(hit),1),비용전=round(g.mean()*100,2),비용후=round(n.mean()*100,2),승률=round((n>0).mean()*100),플러스해_비용후=f"{(y>0).sum()}/{len(y)}",플러스해_비용전=f"{(yg>0).sum()}/{len(yg)}",최근3년_비용후=round(n[n.index.get_level_values(0)>='2024'].mean()*100,2)))
    print(rows[-1],flush=True)
pd.DataFrame(rows).to_csv('/tmp/vb/run5.csv',index=False)
