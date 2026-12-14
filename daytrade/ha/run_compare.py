"""하이킨아시 매매 비교 실행 (D-061 비교 항목 + D-069 수정안 A1~B5).

사용:
    python -m daytrade.ha.run_compare --data data/minutes --panel data/daily_panel.csv --market data/market --out results
결과: 기간별(전체 / 앞 75% 고르기 / 뒤 25% 확인) 표를 CSV와 화면에 출력.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from daytrade.backtest_day import load_market
from daytrade.ha.bt_ha import BASE, load_days, load_pickles, load_prev, run

KEYS = ["return", "trades", "win_rate", "avg_win", "avg_loss", "payoff", "expect", "mdd", "loss_months", "months"]


def grid_base():
    out = []
    for bar in (1, 3):
        for g in (0.03, 0.05):
            for mt in (None, 2):
                out.append((f"기본 {bar}분 포기{int(g*100)}% 횟수{'무제한' if mt is None else mt}",
                            {"bar": bar, "giveup": g, "max_trades": mt}))
    return out


MODS = [
    ("A1 +1%전 음봉무시·절반익절·VWAP", {"a1": True}),
    ("A2 눌림 깊이1.5%·거래량 감소", {"a2": True}),
    ("A3 손절 -0.3%·최소1%·최대4%", {"a3": True}),
    ("B1 매수 11:00까지", {"b1": "110000"}),
    ("B1' 매수 13:00까지", {"b1": "130000"}),
    ("B2 VWAP 위에서만", {"b2": True}),
    ("B3 하루 -3% 중단", {"b3": 0.03}),
    ("B4 동시 위험 합계 3%", {"b4": 0.03}),
    ("B5 코스닥150 -1% 이하 쉼", {"b5": -0.01}),
    ("B6 연속 손절 2번 중단", {"b6": 2}),
]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/minutes")
    ap.add_argument("--panel", default="data/daily_panel.csv")
    ap.add_argument("--market", default="data/market")
    ap.add_argument("--market-code", default="229200")
    ap.add_argument("--out", default="results_ha")
    ap.add_argument("--split", type=float, default=0.75)
    ap.add_argument("--pickles", default="", help="prep_s4 결과 폴더 (있으면 --data/--panel 대신 사용)")
    a = ap.parse_args(argv)
    if a.pickles:
        all_days, mkt = load_pickles(Path(a.pickles))
        dates = [d for d, _, _ in all_days]
        load = lambda s, e: [x for x in all_days if s <= x[0] <= e]
    else:
        data = Path(a.data)
        prev = load_prev(Path(a.panel))
        mkt = load_market(Path(a.market), a.market_code)
        dates = sorted(p.name for p in data.iterdir() if p.is_dir() and p.name in prev)
        load = lambda s, e: load_days(data, prev, s, e)
    cut = dates[int(len(dates) * a.split)]
    periods = {"전체": (dates[0], dates[-1]), "고르기": (dates[0], dates[int(len(dates) * a.split) - 1]),
               "확인": (cut, dates[-1])}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []

    def go(name, over):
        cfg = {**BASE, **over}
        for pname, (s, e) in periods.items():
            r = run(load(s, e), cfg, mkt)
            row = {"이름": name, "기간": pname, "시작": s, "끝": e, **{k: r[k] for k in KEYS}}
            rows.append(row)
            print(f"{name:32s} {pname:4s} 수익 {r['return']*100:7.1f}%  거래 {r['trades']:4d}  승률 {r['win_rate']*100:4.0f}%  "
                  f"손익비 {r['payoff']:.2f}  1회평균 {r['expect']*100:5.2f}%  MDD {r['mdd']*100:6.1f}%", flush=True)
            if pname == "전체":
                with (out / f"trades_{name.split()[0]}_{len(rows)}.csv").open("w", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f)
                    w.writerow(["date", "code", "entry_t", "entry", "qty", "exit_t", "exit", "reason", "pnl", "ret"])
                    for t in r["_trades"]:
                        w.writerow([t.date, t.code, t.entry_t, round(t.entry, 1), t.qty, t.exit_t, round(t.exit, 1),
                                    t.reason, round(t.pnl), round(t.ret, 5)])
        return rows[-2]["return"]  # 고르기 기간 수익

    best, best_r = None, -9
    for name, over in grid_base():
        r = go(name, over)
        if r > best_r:
            best, best_r = (name, over), r
    print(f"\n고르기 기간 최고 기본: {best[0]}\n")
    base_name, base_over = best
    good: dict = {}  # 키별로 고르기 기간 수익이 기본보다 좋았던 값 중 최고
    for name, over in MODS:
        r = go(f"{name} (+{base_name})", {**base_over, **over})
        for k, v in over.items():
            if r > best_r and (k not in good or r > good[k][0]):
                good[k] = (r, v)
    if good:
        combo = {k: v for k, (_, v) in good.items()}
        go(f"좋았던 것 모두 ({','.join(sorted(combo))})", {**base_over, **combo})
    with (out / "compare.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
