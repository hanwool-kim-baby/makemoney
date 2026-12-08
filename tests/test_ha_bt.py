from daytrade.backtest_day import Bar
from daytrade.ha.bt_ha import BASE, run_day, select_watch, stock_signals


def t(m):
    return f"{9 + m // 60:02d}{m % 60:02d}00"


def make(prices, vol=100000):
    """종가 목록 → 1분봉 (시가=직전 종가)."""
    out, p0 = [], prices[0]
    for i, c in enumerate(prices):
        o = p0 if i else c
        out.append(Bar(t(i), o, max(o, c) * 1.001, min(o, c) * 0.999, c, vol))
        p0 = c
    return out


def scenario():
    # 전일 10000. 상승(+5%) → 눌림 3봉 → 반등 여러 봉 → 하락
    up = [10000 + 100 * i for i in range(1, 7)]          # 10100..10600
    pull = [10550, 10500, 10450]
    rebound = [10500, 10560, 10620, 10680, 10740, 10800]
    fall = [10700, 10600, 10500] + [10500] * 400
    return make(up + pull + rebound + fall)


def test_watch_and_signal():
    bars = scenario()
    cfg = {**BASE, "min_amount": 0}
    w = select_watch({"000001": bars}, {"000001": 10000}, cfg)
    assert w["000001"] == t(3)  # 10400 → +4% 처음 도달
    sigs = stock_signals("000001", bars, w["000001"], 10000, cfg)
    assert sigs, "눌림 후 양봉 2개면 신호"
    s = sigs[0]
    assert s.t == t(11)  # HA는 늦게 바뀜: 음봉 2개(8·9분) 뒤 양봉 2개째(11분) 마감
    assert s.stop < 10450


def test_run_day_sizing_and_exit():
    bars = scenario()
    cfg = {**BASE, "min_amount": 0}
    cash, trades = run_day("20260101", {"000001": bars}, {"000001": 10000}, 1_000_000, cfg)
    assert trades
    tr = trades[0]
    assert tr.entry_t == t(12)  # 다음 1분봉 시가
    risk = tr.qty * (tr.entry - stock_signals("000001", bars, t(3), 10000, cfg)[0].stop)
    assert risk <= 1_000_000 * 0.01 + 1
    assert tr.exit_t > tr.entry_t


def test_overheat_excluded():
    bars = make([10000 * 1.21] * 60)
    w = select_watch({"000001": bars}, {"000001": 10000}, {**BASE, "min_amount": 0})
    assert "000001" not in w



def test_b6_stops_after_two_consecutive_stops():
    """3종목이 20분 간격으로 같은 패턴(매수 뒤 급락 손절) → b6=2면 2번째 손절 뒤 3번째는 안 삼."""
    base = [10000 + 100 * i for i in range(1, 7)] + [10550, 10500, 10450, 10500, 10560, 10620] + [9000] * 300
    day = {c: make([10000] * (20 * n) + base) for n, c in enumerate(["000001", "000002", "000003"])}
    prev = {c: 10000 for c in day}
    cfg = {**BASE, "min_amount": 0}
    _, tr_all = run_day("20260101", day, prev, 1_000_000, cfg)
    _, tr_b6 = run_day("20260101", day, prev, 1_000_000, {**cfg, "b6": 2})
    assert [t.reason for t in tr_all] == ["stop"] * 3
    assert len(tr_b6) == 2
