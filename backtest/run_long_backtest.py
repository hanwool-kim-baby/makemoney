"""긴 과거 기간 백테스트 일괄 실행 (marcap 데이터).

준비:
  git clone --depth 1 https://github.com/FinanceData/marcap <dir>/marcap
  git clone --depth 1 https://github.com/FinanceData/fdr_krx_data_cache <dir>/fdr   (지수: data/index/year_ks11, year_kq11)
사용: python run_long_backtest.py --marcap <dir>/marcap/data --index <dir>/fdr/data/index --out results/long [--periods 기간이름,...]

결과: <out>/summary.csv, <out>/yearly.csv, 기간별 거래내역·자산곡선 csv
합격 기준(D-025): 비용 후 수익 플러스 + 같은 기간 코스피보다 높음 + MDD 20% 이내 + 승률 35% 이상
"""
import argparse, glob, os, sys
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest_swing as bt
import build_panel_marcap as bpm

# 기간 (사용자 확인 대상: docs/research 참고)
PERIODS = {
    "튜닝_2018-2023": ("2018-01-02", "2023-12-28"),
    "검증_2024-2025": ("2024-01-02", "2025-12-30"),
    "2026": ("2026-01-02", "2026-12-31"),
    "유사_2002-10": ("2002-10-25", "2003-01-27"),
    "유사_2008-11": ("2008-11-28", "2009-02-27"),
    "유사_2011-10": ("2011-10-07", "2012-01-09"),
    "유사_2020-04": ("2020-04-13", "2020-07-13"),
}
# 연도별 따로 (매년 100만원으로 새로 시작: MDD 정지 이후 구간도 보기 위함)
for _y in range(2018, 2027):
    PERIODS[f"연도_{_y}"] = (f"{_y}-01-01", f"{_y}-12-31")
DEFAULT_PERIODS = [k for k in PERIODS if not k.startswith("연도_")]


def load_index(index_dir, name):
    files = sorted(glob.glob(os.path.join(index_dir, f"year_{name}", "*.csv")))
    df = pd.concat(pd.read_csv(f, index_col=0, parse_dates=True, encoding="utf-8-sig") for f in files)
    s = df["Close"]
    return s[~s.index.duplicated(keep="last")].sort_index()


def idx_ret(s, dates):
    a = s.reindex(dates).dropna()
    # 기간 첫날 종가 기준 (전략도 첫날 종가부터 매수 가능)
    return a.iloc[-1] / a.iloc[0] - 1 if len(a) > 1 else float("nan")


def judge(row):
    return (row["수익률"] > 0) and (row["수익률"] > row["코스피"]) and (row["MDD"] > -0.20) and (row["승률"] >= 0.35)


def stats(ec, tr, capital):
    closed = tr.dropna(subset=["trade_pnl"]) if len(tr) and "trade_pnl" in tr else pd.DataFrame({"trade_pnl": []})
    wins = closed[closed.trade_pnl > 0]; losses = closed[closed.trade_pnl <= 0]
    return dict(
        시작금=capital, 최종금=round(ec.iloc[-1]), 수익률=ec.iloc[-1] / capital - 1,
        MDD=(ec / ec.cummax() - 1).min(), 거래수=len(closed),
        승률=len(wins) / len(closed) if len(closed) else 0.0,
        손익비=(wins.trade_pnl.mean() / -losses.trade_pnl.mean()) if len(wins) and len(losses) and losses.trade_pnl.mean() < 0 else None,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--marcap", required=True); ap.add_argument("--index", required=True)
    ap.add_argument("--out", default="results/long")
    ap.add_argument("--periods", default=",".join(DEFAULT_PERIODS), help="기간 이름 목록, 또는 yearly(연도별 따로)")
    ap.add_argument("--min-amount-today", type=float, default=None, help="당일 거래대금 하한(원) 덮어쓰기, 참고 실험용")
    ap.add_argument("--fixed-tax", action="store_true", help="연도별 세율 대신 CFG tax 고정값 사용")
    ap.add_argument("--no-warn-proxy", action="store_true", help="투자경고 대체 필터 끄기")
    ap.add_argument("--set", action="append", default=[], metavar="키=값",
                    help="CFG 값 덮어쓰기(비교 실험용, 예: --set risk_per_trade=0.03). 여러 번 사용 가능")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    bt.CFG["tax_by_date"] = not a.fixed_tax
    bt.CFG["warn_proxy"] = not a.no_warn_proxy
    if a.min_amount_today is not None:
        bt.CFG["min_amount_today"] = a.min_amount_today
    for kv in a.set:
        k, v = kv.split("=", 1)
        if k not in bt.CFG:
            raise SystemExit(f"CFG에 없는 키: {k}")
        bt.CFG[k] = eval(v, {}, {})  # 숫자·None·True/False·튜플
    os.makedirs(a.out, exist_ok=True)
    ks, kq = load_index(a.index, "ks11"), load_index(a.index, "kq11")

    rows, yearly = [], []
    names = [k for k in PERIODS if k.startswith("연도_")] if a.periods == "yearly" else a.periods.split(",")
    for name in names:
        start, end = PERIODS[name]
        start = str(max(pd.Timestamp(start), ks.index[ks.index >= start][0]).date())
        ws = (pd.Timestamp(start) - pd.Timedelta(days=150)).strftime("%Y-%m-%d")
        panel = bpm.build(bpm.load(a.marcap, ws, end))
        ec, tr = bt.run(panel, ks, kq, start, end)
        r = dict(기간=name, 시작=start, 끝=str(ec.index[-1].date()), **stats(ec, tr, bt.CFG["capital"]),
                 코스피=idx_ret(ks, ec.index), 코스닥=idx_ret(kq, ec.index))
        r["합격"] = judge(r)
        rows.append(r)
        print({k: (f"{v:+.1%}" if k in ("수익률", "MDD", "코스피", "코스닥") else v) for k, v in r.items()}, flush=True)
        base = os.path.join(a.out, f"{name}{a.tag}")
        tr.to_csv(base + "_trades.csv", index=False, encoding="utf-8-sig")
        ec.to_csv(base + "_equity.csv", header=["equity"], encoding="utf-8-sig")
        # 긴 기간은 연도별로도 나눠 봄
        if ec.index[-1].year > ec.index[0].year:
            closed = tr.dropna(subset=["trade_pnl"]) if len(tr) else tr
            for y, e in ec.groupby(ec.index.year):
                prev = ec[ec.index.year < y]
                e0 = prev.iloc[-1] if len(prev) else bt.CFG["capital"]
                cy = closed[pd.to_datetime(closed.date).dt.year == y] if len(closed) else closed
                yearly.append(dict(기간=name, 연도=y, 수익률=e.iloc[-1] / e0 - 1,
                                   MDD=(pd.concat([pd.Series([e0]), e]) / pd.concat([pd.Series([e0]), e]).cummax() - 1).min(),
                                   거래수=len(cy), 승률=(cy.trade_pnl > 0).mean() if len(cy) else 0.0,
                                   코스피=idx_ret(ks, e.index.insert(0, prev.index[-1]) if len(prev) else e.index),
                                   코스닥=idx_ret(kq, e.index.insert(0, prev.index[-1]) if len(prev) else e.index)))
    pd.DataFrame(rows).to_csv(os.path.join(a.out, f"summary{a.tag}.csv"), index=False, encoding="utf-8-sig")
    if yearly:
        pd.DataFrame(yearly).to_csv(os.path.join(a.out, f"yearly{a.tag}.csv"), index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
