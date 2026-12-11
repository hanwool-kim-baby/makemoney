exec(open('/tmp/vb/run7.py').read().split("for k in [0.5,1.0]")[0])
rows=[]
big=rank<=200; mkt=mk(up(kq,20))&mk(up(ks,20))
for k in [1.0,1.5]:
    for nm,f in {'시총200':big,'시총200&두지수>20일선':big&mkt,'시총500&두지수>20일선':(rank<=500)&mkt}.items():
        test(nm,k,f,'다음날시가')
