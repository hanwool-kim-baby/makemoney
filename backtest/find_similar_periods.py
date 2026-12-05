"""현재 코스피 추세와 비슷했던 과거 시기 찾기.
방법: 최근 120거래일의 지수 경로(정규화 로그 누적수익) 상관계수 + 추세 특징(20/60/120/250일 수익률, 20일 변동성, 20·60일선 대비 위치) 거리.
사용: python find_similar_periods.py <KS11 csv>
"""
import sys, numpy as np, pandas as pd

def features(c, i):
    f = {}
    for n in (20, 60, 120, 250):
        f[f"r{n}"] = np.log(c.iloc[i] / c.iloc[i - n])
    lr = np.log(c).diff()
    f["vol20"] = lr.iloc[i - 19:i + 1].std() * np.sqrt(250)
    f["ma20"] = np.log(c.iloc[i] / c.iloc[i - 19:i + 1].mean())
    f["ma60"] = np.log(c.iloc[i] / c.iloc[i - 59:i + 1].mean())
    return pd.Series(f)

def main(path, W=120, H=63, top=8):
    c = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0].dropna()
    now = len(c) - 1
    cur_path = np.log(c.iloc[now - W:now + 1].values); cur_path = cur_path - cur_path[0]
    cur_f = features(c, now)
    rows = []
    for i in range(260, now - H):
        p = np.log(c.iloc[i - W:i + 1].values); p = p - p[0]
        corr = np.corrcoef(cur_path, p)[0, 1]
        rows.append((c.index[i], corr, features(c, i)))
    F = pd.DataFrame([r[2] for r in rows], index=[r[0] for r in rows])
    sd = F.std()
    dist = (((F - cur_f) / sd) ** 2).sum(axis=1) ** 0.5
    df = pd.DataFrame({"corr": [r[1] for r in rows], "dist": dist.values}, index=F.index)
    df["score"] = df["corr"] - 0.25 * df["dist"]
    picks = []
    for d, r in df.sort_values("score", ascending=False).iterrows():
        if all(abs((d - p).days) > 180 for p in picks):
            picks.append(d)
        if len(picks) == top: break
    print("현재", c.index[now].date(), cur_f.round(3).to_dict())
    out = []
    for d in picks:
        i = c.index.get_loc(d)
        fwd = c.iloc[i + H] / c.iloc[i] - 1
        out.append({"기준일": d.date(), "경로상관": round(df.loc[d, "corr"], 2), "특징거리": round(df.loc[d, "dist"], 2),
                    "이후3개월 지수": f"{fwd*100:+.1f}%", "다음3개월": f"{c.index[i+1].date()}~{c.index[i+H].date()}",
                    **{k: round(v, 3) for k, v in features(c, i).items()}})
    res = pd.DataFrame(out)
    print(res.to_string(index=False))
    return res

if __name__ == "__main__":
    main(sys.argv[1])
