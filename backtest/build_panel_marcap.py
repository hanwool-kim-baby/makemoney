"""긴 과거 기간용 패널 만들기: FinanceData/marcap 데이터셋(KRX 일별 전종목, 1995~현재) → backtest_swing 패널.

marcap 데이터는 그날 상장돼 있던 모든 종목을 담고 있어 상장폐지 종목도 포함된다 (생존편향 없음).
수정주가가 아니므로 액면분할·무상증자 같은 권리 변동일은 CorpAction=1로 표시하고, 백테스트는 그런 날
보유분을 전일가로 정리하고 이후 25일간 신규 진입을 막는다 (build_panel.py와 같은 방식).

사용: python build_panel_marcap.py <marcap_data_dir> <start> <end> <out.pkl> [--warmup-days 120]
  marcap_data_dir: git clone https://github.com/FinanceData/marcap 의 data/ 폴더 (marcap-YYYY.parquet)
"""
import argparse, os, numpy as np, pandas as pd

FIELDS = ["Open", "High", "Low", "Close", "Volume", "Amount", "Marcap", "ChagesRatio", "Stocks"]


def load(data_dir, start, end):
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    frames = []
    for y in range(s.year, e.year + 1):
        p = os.path.join(data_dir, f"marcap-{y}.parquet")
        if not os.path.exists(p):
            raise SystemExit(f"없음: {p}")
        df = pd.read_parquet(p, columns=["Date", "Code", "Name", "Market", "Dept", "Open", "High", "Low", "Close",
                                         "Volume", "Amount", "Marcap", "ChangesRatio", "Stocks"])
        frames.append(df[(df.Date >= s) & (df.Date <= e)])
    raw = pd.concat(frames, ignore_index=True).rename(columns={"ChangesRatio": "ChagesRatio"})
    raw["Code"] = raw["Code"].astype(str).str.zfill(6)
    raw = raw.drop_duplicates(["Date", "Code"], keep="last")
    return raw


def build(raw):
    P = {f: raw.pivot(index="Date", columns="Code", values=f).apply(pd.to_numeric, errors="coerce") for f in FIELDS}
    good = P["Close"].notna().sum(axis=1) > 100          # 비어 있는 날짜 제외
    P = {k: v.loc[good] for k, v in P.items()}
    meta = raw.sort_values("Date").groupby("Code").last()[["Name", "Market", "Dept"]]
    dept = raw.pivot(index="Date", columns="Code", values="Dept").reindex(P["Close"].index)
    c = P["Close"].where(P["Close"] > 0)
    ratio = c / c.shift(1)
    # 가격제한폭: 2015-06-15 이전 ±15%, 이후 ±30%. 이를 넘는 종가 변화 = 권리 변동
    lim = pd.Series(np.where(c.index < pd.Timestamp("2015-06-15"), 0.155, 0.305), index=c.index)
    out_of_limit = ratio.gt(1 + lim, axis=0) | ratio.lt(1 - lim, axis=0)
    # 상장주식수가 5% 넘게 바뀌고 실제 종가 변화가 거래소 등락률(기준가 대비)과 2%p 넘게 다르면 권리락 등으로 봄
    stocks = P["Stocks"]
    st_chg = (stocks / stocks.shift(1) - 1).abs() > 0.05
    mismatch = ((ratio - 1) * 100 - P["ChagesRatio"]).abs() > 2
    P["CorpAction"] = (out_of_limit | (st_chg & mismatch)).astype(float)
    return {"P": P, "meta": meta, "dept": dept}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir"); ap.add_argument("start"); ap.add_argument("end"); ap.add_argument("out")
    ap.add_argument("--warmup-days", type=int, default=120, help="지표 계산용으로 start 앞에 더 읽을 달력일 수")
    a = ap.parse_args()
    s = (pd.Timestamp(a.start) - pd.Timedelta(days=a.warmup_days)).strftime("%Y-%m-%d")
    panel = build(load(a.data_dir, s, a.end))
    pd.to_pickle(panel, a.out)
    c = panel["P"]["Close"]
    print("dates", len(c.index), c.index[0].date(), c.index[-1].date(), "codes", c.shape[1],
          "corp-action events", int(panel["P"]["CorpAction"].sum().sum()))


if __name__ == "__main__":
    main()
