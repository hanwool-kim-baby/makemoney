"""가짜 증권사로 하루~이틀 매매 흐름을 돌려 본다 (실제 API 호출 없음)."""
from datetime import datetime

import pytest

from bot import engine as eng
from bot import strategy as st
from bot.notifier import Notifier
from bot.state import StateStore


class FakeBroker:
    def __init__(self):
        self.quotes: dict[str, st.Quote] = {}
        self.hist: dict[str, st.DailyHistory] = {}
        self.index = [100.0 + i for i in range(25)]   # 기본: 지수 20일선 위 (매수 가능)
        self.orders = []
        self.holdings: dict[str, int] = {}

    def quote(self, code):
        return self.quotes[code]

    def daily_history(self, code, end, days=60):
        return [], self.hist[code]

    def index_closes(self, idx, end, days=45):
        return self.index

    def balance(self):
        return {c: dict(qty=q) for c, q in self.holdings.items() if q}, {}

    def buyable_cash(self, code):
        return 1e9

    def order_market(self, side, code, qty):
        self.orders.append((side, code, qty))
        self.holdings[code] = self.holdings.get(code, 0) + (qty if side == "buy" else -qty)
        return str(len(self.orders))

    def fill_of(self, order_no, code, day):
        side, c, qty = self.orders[int(order_no) - 1]
        return qty, self.quotes[c].price


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(eng.time, "sleep", lambda s: None)


def setup(tmp_path):
    b = FakeBroker()
    closes = [10_000 * (1 + 0.002 * i) for i in range(25)]
    b.hist["000100"] = st.DailyHistory(closes=closes, amounts=[200e8] * 25)
    last = closes[-1]
    b.quotes["000100"] = st.Quote("000100", "테스트", price=last * 1.03, open=last * 0.97, high=last * 1.035,
                                  low=last * 0.965, amount=500e8, marcap=5000e8)
    clock = Clock(datetime(2026, 12, 7, 8, 0))
    n = Notifier()
    e = eng.Engine(b, StateStore(tmp_path, 1_000_000), n,
                   universe_fn=lambda d: [dict(code="000100", name="테스트", market="KOSPI")], clock=clock)
    return b, e, clock, n


def test_full_cycle(tmp_path):
    b, e, clock, n = setup(tmp_path)
    e.premarket()
    clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    assert e.s["candidates"][0]["code"] == "000100"
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    pos = e.s["positions"]["000100"]
    assert b.orders[0][0] == "buy" and pos["qty"] == b.orders[0][2] and pos["add_qty"] > 0
    assert e.s["cash"] < 1_000_000
    first_qty, entry_high = pos["qty"], pos["entry_high"]
    # 진입 당일에는 장중 판단 없음
    e.monitor(); assert len(b.orders) == 1
    clock.t = datetime(2026, 12, 7, 15, 40); e.report()

    # 다음 날: 전일 고가 돌파 → 불타기, 그리고 +10% 도달 → 절반 익절
    clock.t = datetime(2026, 12, 8, 8, 0); e.premarket()
    q = b.quotes["000100"]
    q.price = entry_high * 1.01
    clock.t = datetime(2026, 12, 8, 9, 0, 30); e.open_check()
    assert b.orders[1][0] == "buy" and e.s["positions"]["000100"]["add_qty"] == 0
    total = e.s["positions"]["000100"]["qty"]
    assert total > first_qty
    q.price = e.s["positions"]["000100"]["avg_cost"] * 1.11   # +10% 익절 (D-042)
    clock.t = datetime(2026, 12, 8, 10, 0); e.monitor()
    assert b.orders[2] == ("sell", "000100", total // 2) and e.s["positions"]["000100"]["took1"]
    pos = e.s["positions"]["000100"]
    assert pos["stop"] == pytest.approx(pos["avg_cost"])   # 익절 후 남은 물량 손절가 = 본전 (D-076)

    # 20일선 아래로 마감 → 전량 청산
    q.price = 9_000
    clock.t = datetime(2026, 12, 8, 15, 12); e.close()
    assert "000100" not in e.s["positions"]
    assert b.holdings["000100"] == 0
    assert any("거래 종료" in m for m in n.sent)


def test_index_weak_no_entry(tmp_path):
    b, e, clock, n = setup(tmp_path)
    b.index = [100.0 - i for i in range(25)]   # 지수 20일선 아래 → 신규 매수 안 함 (D-040)
    e.premarket(); clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    assert b.orders == [] and e.s["positions"] == {}


def test_gap_down_stop(tmp_path):
    b, e, clock, n = setup(tmp_path)
    e.premarket(); clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    stop = e.s["positions"]["000100"]["stop"]
    b.quotes["000100"].price = stop * 0.97
    clock.t = datetime(2026, 12, 8, 9, 0, 30); e.open_check()
    assert "000100" not in e.s["positions"] and b.orders[-1][0] == "sell"
    assert any("갭하락" in m for m in n.sent)


def test_halt_blocks_new_entries(tmp_path):
    b, e, clock, n = setup(tmp_path)
    e.s["peak"] = 1_300_000   # 현재 100만 → 최고점 대비 -23%
    e.premarket(); clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    assert e.s["halted"] and b.orders == []
    assert any("봇 정지" in m for m in n.sent)


def test_state_survives_restart(tmp_path):
    b, e, clock, n = setup(tmp_path)
    e.premarket(); clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    e2 = eng.Engine(b, StateStore(tmp_path, 1_000_000), Notifier(), universe_fn=lambda d: [], clock=clock)
    assert e2.s["positions"]["000100"]["qty"] == e.s["positions"]["000100"]["qty"]
    assert e2.is_done("close")


def test_dry_run_sends_no_orders(tmp_path):
    b, e, clock, n = setup(tmp_path)
    e.dry_run = True
    e.premarket(); clock.t = datetime(2026, 12, 7, 14, 50); e.scan()
    clock.t = datetime(2026, 12, 7, 15, 12); e.close()
    assert b.orders == [] and e.s["positions"]["000100"]["qty"] > 0
