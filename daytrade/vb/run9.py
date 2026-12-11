exec(open('/tmp/vb/bt.py').read())
# 익절 +10%(절반)/+15%(나머지), 손절 -3%(절반)/-5%(나머지), 아니면 15:17(종가) 청산. 일봉이라 같은 날 위아래 모두 닿으면 순서 모름 -> 비관(손절 먼저)/낙관(익절 먼저) 두 경우
k=0.5; tgt=O+k*R5
m=(base&(R5>0)&(tgt<pc*1.3)&trend&(H>=tgt)).loc['2010':'2026-11']
e=tgt.loc['2010':'2026-11']*(1+slip)
hi=H.loc['2010':'2026-11']/e-1; lo=L.loc['2010':'2026-11']/e-1; cl=C.loc['2010':'2026-11']*(1-slip)/e-1
def leg(tp,sl,pess):
    up=hi>=tp; dn=lo<=-sl
    r=cl.copy()
    r=r.where(~up,tp); r=r.where(~dn,-sl)
    both=up&dn
    r=r.where(~both,-sl if pess else tp)
    return r
for pess in [True,False]:
    r=0.5*leg(0.10,0.03,pess)+0.5*leg(0.15,0.05,pess)
    cost=(fee*2+tax).loc['2010':'2026-11']
    n=(r.where(m).stack().dropna())
    d=n.index.get_level_values(0); n=n-cost.reindex(d).values
    base_r=(cl.where(m).stack().dropna()); base_r=base_r-cost.reindex(base_r.index.get_level_values(0)).values
    y=n.groupby(d.year).mean()
    print('비관' if pess else '낙관',f"익절손절 규칙 {n.mean()*100:.2f}% / 종가매도만 {base_r.mean()*100:.2f}% 플러스해 {(y>0).sum()}/17")
hit10=(hi>=0.10).where(m).stack().dropna().mean(); hit3=(lo<=-0.03).where(m).stack().dropna().mean(); hit15=(hi>=0.15).where(m).stack().dropna().mean(); hit5=(lo<=-0.05).where(m).stack().dropna().mean()
print(f"+10% 도달 {hit10*100:.1f}% +15% {hit15*100:.1f}% -3% {hit3*100:.1f}% -5% {hit5*100:.1f}%")
