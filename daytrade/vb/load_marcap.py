import pandas as pd, numpy as np, glob
fs=[f for f in sorted(glob.glob('/tmp/dl/marcap/data/marcap-20*.parquet')) if int(f[-12:-8])>=2009]
cols=['Date','Code','Name','Market','Dept','Open','High','Low','Close','Volume','Amount']
d=pd.concat([pd.read_parquet(f,columns=cols) for f in fs])
d=d[d.Market.isin(['KOSPI','KOSDAQ','KOSDAQ GLOBAL'])]
d['Date']=pd.to_datetime(d.Date)
d=d.drop_duplicates(['Date','Code'])
P={}
for c in ['Open','High','Low','Close','Volume','Amount']:
    P[c]=d.pivot(index='Date',columns='Code',values=c).astype('float32')
meta=d.sort_values('Date').groupby('Code').last()[['Name']]
bad=d[d.Name.str.contains('스팩|기업인수목적|ETN|리츠|REIT',regex=True)|d.Dept.fillna('').str.contains('관리')]
P['Bad']=bad.assign(v=1.0).pivot(index='Date',columns='Code',values='v').reindex_like(P['Close']).fillna(0).astype(bool)
pd.to_pickle(P,'/tmp/vb/panel.pkl'); print(P['Close'].shape)
