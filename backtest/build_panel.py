"""KRX 일별 전종목 스냅샷(csv 폴더) → 수정주가 패널(parquet/pickle).
스냅샷 출처: FinanceData/fdr_krx_data_cache (FinanceDataReader가 쓰는 KRX 캐시, 2026-03 이후 제공).
사용: python build_panel.py <snap_dir> <out.pkl>
"""
import sys, glob, os, numpy as np, pandas as pd

def main(snap_dir, out):
    frames = []
    for p in sorted(glob.glob(os.path.join(snap_dir, "*.csv"))):
        d = pd.Timestamp(os.path.basename(p)[:-4])
        df = pd.read_csv(p, dtype={"Code": str})
        df["Date"] = d
        frames.append(df[["Date", "Code", "Name", "Market", "Dept", "Open", "High", "Low", "Close",
                          "Volume", "Amount", "Marcap", "ChagesRatio"]])
    raw = pd.concat(frames)
    fields = ["Open", "High", "Low", "Close", "Volume", "Amount", "Marcap", "ChagesRatio"]
    P = {f: raw.pivot(index="Date", columns="Code", values=f).apply(pd.to_numeric, errors="coerce") for f in fields}
    good = P["Close"].notna().mean(axis=1) > 0.5   # 내용이 비어 있는 스냅샷 날짜 제외
    P = {k: v.loc[good] for k, v in P.items()}
    meta = raw.sort_values("Date").groupby("Code").last()[["Name", "Market", "Dept"]]
    dept = raw.pivot(index="Date", columns="Code", values="Dept").loc[good[good].index]
    # 수정주가 대신 이벤트 표시: 하루 가격제한폭(±30%)을 넘는 종가 변화 = 액면분할·병합 등 권리 변동.
    # (스냅샷의 등락률 값은 일부 날짜에서 불일치가 있어 보정에 쓰지 않음)
    c = P["Close"]
    ratio = c / c.shift(1)
    P["CorpAction"] = ((ratio > 1.31) | (ratio < 0.69)).astype(float)
    factor = P["CorpAction"]
    pd.to_pickle({"P": P, "meta": meta, "dept": dept}, out)
    print("dates", len(c.index), c.index[0].date(), c.index[-1].date(), "codes", c.shape[1],
          "corp-action events", int(factor.sum().sum()))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
