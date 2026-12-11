exec(open('/tmp/vb/bt.py').read())
MC=P['Marcap'].shift(1); rank=MC.rank(axis=1,ascending=False)
print('last date',C.index[-1])
hitany=None
for R in [R1,R5]:
    tgt=O+0.3*R
    h=base&(R>0)&(tgt<pc*1.3)&trend&(H>=tgt)&(rank<=200)
    hitany=h if hitany is None else (hitany|h)
h=hitany.loc['2025-11-26':'2026-12-04']
s=h.stack(); s=s[s]
df=pd.DataFrame({'Date':s.index.get_level_values(0).strftime('%Y%m%d'),'Code':s.index.get_level_values(1)})
print(len(df), df.Date.nunique(), len(df)/df.Date.nunique())
df.to_csv('/home/user/makemoney/daytrade/vb_top200_breakouts.csv',index=False)
