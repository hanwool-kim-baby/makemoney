import pandas as pd, requests, os, concurrent.futures as cf
c=pd.read_csv('/tmp/ks11.csv',index_col=0,parse_dates=True)
dates=[d.strftime('%Y-%m-%d') for d in c.index if d>=pd.Timestamp('2026-03-01')]
def get(d):
    p=f'/tmp/snap/{d}.csv'
    if os.path.exists(p): return d,'cached'
    r=requests.get(f'https://raw.githubusercontent.com/FinanceData/fdr_krx_data_cache/refs/heads/master/data/listing/krx/{d}.csv',timeout=60)
    if r.status_code==200: open(p,'wb').write(r.content)
    return d,r.status_code
with cf.ThreadPoolExecutor(8) as ex:
    res=list(ex.map(get,dates))
miss=[d for d,s in res if s not in (200,'cached')]
print(len(dates),'missing',len(miss),miss[:10],miss[-5:])
