import numpy as np
import pandas as pd
import pytest

import backtest_swing as bt
from bot import strategy as st


def test_params_match_backtest():
    """봇과 백테스트의 매매기준 숫자가 같아야 한다 (한쪽만 바꾸는 실수 방지)."""
    bot_only = {"max_cost_to_risk"}
    assert bt.CFG["min_amount_today"] is None and st.PARAMS["min_amount_today"] == 0   # 둘 다 '하한 없음' (D-041)   # 실시간 진입 점검(D-035)에만 쓰는 값
    for k, v in st.PARAMS.items():
        if k in bot_only or k == "min_amount_today":
            continue
        assert bt.CFG[k] == pytest.approx(v), k
    assert bt.CFG["open_filter"] is True and bt.CFG["entry_mode"] == "close"
    # 봇이 지원하지 않는 실험용 옵션은 꺼져 있어야 한다
    assert bt.CFG["partial_on_ma5"] and bt.CFG["trail_pct"] is None and bt.CFG["rs_min"] is None
    assert bt.CFG["near_high"] is None and not bt.CFG["ma60_filter"] and bt.CFG["day_ret_max"] is None
    assert bt.CFG["entry_types"] == ("cross",) and bt.CFG["take1_atr"] is None and bt.CFG["strong_take1"] is None
    assert not bt.CFG["warn_proxy"] and not bt.CFG["tax_by_date"]
    assert bt.CFG["vp_window"] is None and not bt.CFG["macd_entry"] and not bt.CFG["macd_exit"]


def make_hist(n=25, base=10_000, amt=200e8):
    closes = [base * (1 + 0.002 * i) for i in range(n)]   # 완만한 상승 → 20일선 상승
    return st.DailyHistory(closes=closes, amounts=[amt] * n)


def good_quote(h):
    ma5 = (sum(h.closes[-4:]) + h.closes[-1] * 1.03) / 5
    return st.Quote(code="000100", name="테스트", price=h.closes[-1] * 1.03, open=h.closes[-1] * 0.97,
                    high=h.closes[-1] * 1.035, low=h.closes[-1] * 0.965, amount=500e8, marcap=5000e8)


def test_signal_positive():
    h = make_hist()
    sig = st.check_signal(good_quote(h), h)
    assert sig is not None and sig.strength == pytest.approx(2.5)


@pytest.mark.parametrize("change", [
    dict(amount=300e8),                      # 거래대금 2배 미만
    dict(open=None),                         # 시가가 선 위 (장중 돌파 아님)
    dict(low_close=True),                    # 약한 마감
    dict(tradable=False),                    # 거래정지·경고
    dict(marcap=500e8),                      # 시총 미달
])
def test_signal_negative(change):
    h = make_hist()
    q = good_quote(h)
    if change.get("amount300"):
        q.amount = 299e8; h.amounts = [100e8] * len(h.amounts)
    if change.get("amount"):
        q.amount = change["amount"]
    if "open" in change:
        q.open = q.price * 0.999
    if change.get("low_close"):
        q.high = q.price * 1.2
    if "tradable" in change:
        q.tradable = False
    if change.get("marcap"):
        q.marcap = change["marcap"]
    assert st.check_signal(q, h) is None


def test_overheat_excluded():
    h = make_hist()
    q = good_quote(h)
    q.price = h.closes[-1] * 1.25; q.high = q.price; q.low = q.open
    assert st.check_signal(q, h) is None


def test_stop_and_size():
    assert st.initial_stop(10_000, ma20=9_000) == pytest.approx(9_400)   # 20일선 -1% = 8,910 → 6% 상한(D-043)
    assert st.initial_stop(10_000, ma20=9_600) == pytest.approx(9_504)   # 20일선 -1%
    assert st.initial_stop(10_000, ma20=9_990) == pytest.approx(9_700)   # 3% 하한
    # 3% 위험 → 30,000 / 600 * 10,000 = 500,000 > 1/5 상한 200,000 → 20주, 첫 진입 50% (D-048)
    assert st.position_size(10_000, 9_400, equity=1_000_000, index_weak=False) == (10, 10)
    # 1/5 상한보다 위험 기준이 작은 경우: 계좌 1,000만, 손절폭 6% → 300,000/600*10,000 = 500만 > 200만 → 200주
    assert sum(st.position_size(10_000, 9_400, equity=10_000_000, index_weak=False)) == 200
    # 지수 약세면 매수 안 함 (D-040), 강세장도 50% (D-048)
    assert st.position_size(10_000, 9_400, 1_000_000, True) == (0, 0)
    assert st.position_size(10_000, 9_400, 1_000_000, False, kospi_strong=True) == (10, 10)
    assert st.position_size(400_000, 380_000, 1_000_000, False) == (0, 0)


def test_stop_after_add_never_lowers():
    assert st.stop_after_add(9_700, avg_cost=10_100, qty=30, equity_at_entry=1_000_000) == pytest.approx(9_700)
    assert st.stop_after_add(9_000, avg_cost=10_100, qty=60, equity_at_entry=1_000_000) == pytest.approx(10_100 - 30_000 / 60)


def pos(**kw):
    p = dict(qty=10, avg_cost=10_000, stop=9_500, entry_high=10_200, add_qty=10, took1=False, days=0, below5_streak=0)
    p.update(kw)
    return p


def test_intraday_order():
    assert st.intraday_actions(pos(), 9_400, True)[0].reason.startswith("갭하락")
    assert st.intraday_actions(pos(), 9_500, False)[0].reason == "손절"
    acts = st.intraday_actions(pos(), 11_000, False)          # 전일 고가 돌파 + 평단 +10% (D-042)
    assert [a.kind for a in acts] == ["buy", "sell"]
    assert [a.kind for a in st.intraday_actions(pos(), 10_400, False)] == ["buy"]
    assert st.intraday_actions(pos(days=1), 10_900, False) == []


def test_close_actions():
    closes = [10_000] * 25
    acts, streak = st.close_actions(pos(), 9_000, closes)
    assert acts[0].reason == "20일선 이탈 전량" and acts[0].qty == 10
    up = [9_000] * 20 + [10_000] * 5
    # 5일선 첫 이탈: 절반 (D-042 유지)
    acts, streak = st.close_actions(pos(), 9_990, up)
    assert [(a.reason, a.qty) for a in acts] == [("5일선 이탈 50%", 5)] and streak == 1
    # 이미 절반 판 뒤 첫 이탈: 아무것도 안 함
    acts, streak = st.close_actions(pos(took1=True, qty=5), 9_990, up)
    assert acts == [] and streak == 1
    # 2일 연속 → 전량 (D-042)
    acts, streak = st.close_actions(pos(took1=True, qty=5, below5_streak=1), 9_990, up)
    assert [(a.reason, a.qty) for a in acts] == [("5일선 아래 2일 마감 전량", 5)] and streak == 2
    assert st.close_actions(pos(), 10_500, up)[0] == []


def test_risk_block():
    assert st.risk_block(940, 1000, 1000, 1000)[:2] == (True, False)
    assert st.risk_block(890, 900, 1000, 1000)[:2] == (True, True)
    assert st.risk_block(790, 800, 790, 1000)[:2] == (True, True)
    assert st.risk_block(990, 1000, 1000, 1000)[:2] == (False, False)


def test_signal_matches_backtest_on_random_data():
    """같은 데이터에서 봇의 check_signal 과 백테스트의 신호가 같은지 비교."""
    rng = np.random.default_rng(7)
    n, k = 80, 40
    dates = pd.bdate_range("2026-01-01", periods=n)
    codes = [f"{i:05d}0" for i in range(k)]
    ret = rng.normal(0.003, 0.03, size=(n, k))
    C = pd.DataFrame(10_000 * np.exp(np.cumsum(ret, axis=0)), index=dates, columns=codes).round()
    O = (C.shift(1) * (1 + rng.normal(-0.01, 0.02, size=(n, k)))).fillna(C).round()
    H = np.maximum(C, O) * (1 + np.abs(rng.normal(0, 0.01, size=(n, k))))
    L = np.minimum(C, O) * (1 - np.abs(rng.normal(0, 0.01, size=(n, k))))
    A = pd.DataFrame(rng.uniform(80e8, 600e8, size=(n, k)), index=dates, columns=codes)
    M = pd.DataFrame(5000e8, index=dates, columns=codes)
    P = dict(Close=C, Open=O, High=H, Low=L, Amount=A, Marcap=M, Volume=A / C,
             CorpAction=pd.DataFrame(0.0, index=dates, columns=codes))
    meta = pd.DataFrame({"Name": ["종목"] * k, "Market": ["KOSPI"] * k}, index=codes)
    panel = dict(P=P, meta=meta, dept=pd.DataFrame("", index=dates, columns=codes))
    d = bt.prepare(panel, dates[0], dates[-1])
    checked = hits = 0
    for t in range(30, n):
        for c in codes:
            h = st.DailyHistory(closes=list(C[c].iloc[:t]), amounts=list(A[c].iloc[:t]))
            q = st.Quote(code=c, name="", price=C[c].iloc[t], open=O[c].iloc[t], high=H[c].iloc[t],
                         low=L[c].iloc[t], amount=A[c].iloc[t], marcap=5000e8)
            mine = st.check_signal(q, h) is not None
            theirs = bool(d["sig"][c].iloc[t])
            assert mine == theirs, (dates[t], c)
            checked += 1; hits += mine
    assert hits > 0, "신호가 하나도 없으면 비교 의미가 없음"


def test_entry_safety_checks():
    """D-035 진입 전 안전 점검."""
    q = st.Quote("000100", "t", price=10_000, open=9_800, high=10_100, low=9_700, amount=500e8)
    assert st.entry_block_reason(q, 9_500) == ""
    assert "손절가" in st.entry_block_reason(q, 10_000)
    # 위험 100원, 왕복 비용+밀림 = 10,000 x (0.03%+0.2%+0.2%) = 43원 → 30원 초과라 차단
    assert "비용" in st.entry_block_reason(q, 9_900)
    q.vi = True
    assert st.entry_block_reason(q, 9_500) == "VI 발동"
    q.vi, q.tradable = False, False
    assert "종목 상태" in st.entry_block_reason(q, 9_500)


def test_stop_after_take1_breakeven():
    # D-076: 1차 익절 후 손절가를 본전으로 올리되, 원래 손절가가 더 높으면 낮추지 않는다
    assert st.stop_after_take1(9_400, 10_000) == 10_000
    assert st.stop_after_take1(10_200, 10_000) == 10_200
    assert st.stop_after_take1(9_400, 10_000, dict(st.PARAMS, be_after_take1=False)) == 9_400
