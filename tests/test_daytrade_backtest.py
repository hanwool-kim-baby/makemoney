from daytrade.backtest_day import CFG, Account, Bar, ha_signals, heikin_ashi, n90_signals, run_day


def t(i):
    h, m = divmod(i, 60)
    return f"{9 + h:02d}{m:02d}00"


def flat(n, px, start=0):
    return [Bar(t(start + i), px, px * 1.001, px * 0.999, px, 100) for i in range(n)]


def test_n90_signal_after_drop_and_big_green():
    bars = [Bar(t(0), 100, 100, 99, 99, 1)]
    bars += [Bar(t(1), 99, 99, 94, 94.5, 1), Bar(t(2), 94.5, 95, 94, 94.6, 1)]   # -6% 이탈
    bars += [Bar(t(3), 94.6, 96.2, 94.5, 96.0, 1)]   # 큰 양봉, 직전 고가 95 돌파
    bars += flat(10, 96, 4)
    s = n90_signals("A", bars)
    assert [x.t for x in s] == [t(3)] and s[0].stop == 94.5


def test_n90_no_signal_without_drop():
    bars = [Bar(t(0), 100, 100, 99, 99.5, 1), Bar(t(1), 99.5, 99.6, 99, 99.2, 1),
            Bar(t(2), 99.2, 101, 99.1, 100.8, 1)] + flat(5, 100.8, 3)
    assert n90_signals("A", bars) == []


def test_heikin_ashi_first_bar():
    ha = heikin_ashi([Bar(t(0), 10, 12, 9, 11, 1)])
    assert ha[0][0] == 10.5 and ha[0][3] == 10.5


def test_ha_pullback_then_two_greens():
    up = [Bar(t(i), 100 + i, 101 + i, 99.5 + i, 101 + i, 1) for i in range(5)]
    down = [Bar(t(5 + i), 104 - i, 104.2 - i, 102 - i, 102.5 - i, 1) for i in range(3)]
    rebound = [Bar(t(8 + i), 101 + 2 * i, 104 + 2 * i, 100.8 + 2 * i, 103.5 + 2 * i, 1) for i in range(4)]
    s = ha_signals("A", up + down + rebound, watch_from=t(0), prev=95)
    assert s and s[0].kind == "ha" and s[0].stop <= 101


def test_run_day_stop_loss_and_costs():
    bars = [Bar(t(0), 100, 100, 99, 99, 1), Bar(t(1), 99, 99, 94, 94.5, 1), Bar(t(2), 94.5, 95, 94, 94.6, 1),
            Bar(t(3), 94.6, 96.2, 94.5, 96.0, 1), Bar(t(4), 96, 96.1, 93, 93.5, 1)] + flat(400, 93.5, 5)
    acct = Account(1_000_000)
    run_day("20261204", {"A": bars}, {"A": 100}, "n90", acct, {**CFG, "causal": False})
    tr = acct.trades[0]
    assert tr.reason == "stop" and tr.pnl < 0
    assert abs(tr.pnl) <= 1_000_000 * CFG["risk_per_trade"] * 1.3   # 손절 시 손실 ≈ 1% (+비용)
