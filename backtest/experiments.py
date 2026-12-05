"""승률 개선 실험: 조건 하나씩/조합을 바꿔 구간별 성과 비교.
구간 A(4~8월)로 고르고 구간 B(9~12월)로 검증한다.
사용: python experiments.py <panel.pkl> <ks11.csv> <kq11.csv> <out.csv>
"""
import sys, copy, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import backtest_swing as bt

BASE = copy.deepcopy(bt.CFG)
VARIANTS = {
    "기본안": {},
    "거래대금 3배": {"amount_mult": 3.0},
    "강한 마감(상단 30%)": {"close_pos_min": 0.7},
    "과열 제외(20일선+15% 이내)": {"max_ext": 1.15},
    "신호일 상승 +15% 이하": {"day_ret_max": 0.15},
    "60일선 위": {"ma60_filter": True},
    "다음 날 고가 돌파 확인 매수": {"entry_mode": "nextday"},
    "손절 최소폭 5%": {"stop_min": 0.05},
    "1차 익절 +3%": {"take1": 0.03},
    "강한 마감+과열 제외": {"close_pos_min": 0.7, "max_ext": 1.15},
    "강한 마감+60일선": {"close_pos_min": 0.7, "ma60_filter": True},
    "강한 마감+과열 제외+60일선": {"close_pos_min": 0.7, "max_ext": 1.15, "ma60_filter": True},
    "다음 날 확인+강한 마감": {"entry_mode": "nextday", "close_pos_min": 0.7},
}
PERIODS = {"A(4/8~8/31)": ("2026-04-08", "2026-08-31"), "B(9/1~12/4)": ("2026-09-01", "2026-12-04")}

def main(panel_p, ks_p, kq_p, out):
    panel = pd.read_pickle(panel_p)
    ks = pd.read_csv(ks_p, index_col=0, parse_dates=True).iloc[:, 0]
    kq = pd.read_csv(kq_p, index_col=0, parse_dates=True).iloc[:, 0]
    rows = []
    for name, ov in VARIANTS.items():
        row = {"조건": name}
        for pname, (s, e) in PERIODS.items():
            bt.CFG.clear(); bt.CFG.update(copy.deepcopy(BASE)); bt.CFG.update(ov)
            ec, tr = bt.run(panel, ks, kq, s, e)
            sm = bt.summarize(ec, tr, bt.CFG["capital"])
            row[f"{pname} 수익률"] = sm["수익률"]; row[f"{pname} 승률"] = sm["승률"]
            row[f"{pname} 거래"] = sm["완료 거래 수"]; row[f"{pname} 손익비"] = sm["손익비"]; row[f"{pname} MDD"] = sm["MDD"]
        rows.append(row); print(row, flush=True)
    df = pd.DataFrame(rows); df.to_csv(out, index=False, encoding="utf-8-sig")
    print(df.to_string(index=False))

if __name__ == "__main__":
    main(*sys.argv[1:5])
