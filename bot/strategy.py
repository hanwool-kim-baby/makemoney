"""매매기준 (docs/02-trading-criteria.md) 을 봇에서 쓰는 순수 함수로 옮긴 것.

- 숫자는 모두 초기값(D-014). 바꿀 때는 decisions.md 에 기록하고 backtest/backtest_swing.py 의 CFG 도 같이 바꾼다.
  (tests/test_strategy.py 가 두 값이 같은지 검사한다.)
- 이 모듈은 API·파일·시간에 의존하지 않는다. 그래서 테스트하기 쉽고, 백테스트와 규칙을 비교하기 쉽다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PARAMS = dict(
    max_positions=5, max_weight=1 / 5, risk_per_trade=0.03,   # 5종목·1/5 (D-048), 1회 최대 손실 3% (D-030)
    min_marcap=1000e8, min_avg_amount=50e8,   # 평균 거래대금 50억 (D-048)
    price_min=1_000, price_max=300_000,
    amount_mult=2.0,               # 수급: 당일 거래대금 >= 20일 평균 x2
    stop_min=0.03, stop_max=0.06,  # 손절폭 3~6% (20일선 -1% 를 그 사이로 맞춤, D-043)
    take1=0.10,                    # 1차 익절 +10%에 절반 (D-042)
    index_weak_scale=0.0,          # 해당 시장 지수가 20일선 아래면 신규 매수 안 함 (D-040)
    daily_stop=-0.05, monthly_stop=-0.10, mdd_stop=-0.20,
    fee=0.00015, tax=0.0020,       # 장부 계산용 수수료·세금 (모의투자 실제 비용과 다를 수 있음)
    slip=0.001,                    # 예상 밀림(한 번 주문당). 백테스트 값, 사용자 확인 대기 (open-questions G9)
    max_cost_to_risk=0.30,         # 왕복 비용+밀림이 주당 위험의 30% 넘으면 진입 차단 (D-035)
    close_pos_min=0.8,             # 강한 마감: 당일 범위 상단 20% (D-048)
    max_ext=1.20,                  # 과열 제외: 종가 ≤ 20일선 +20% (D-048)
    first_frac=0.5,                # 코스피 20일선 아래일 때 1차 진입 50% (나머지는 다음 날 불타기)
    strong_first_frac=0.5,         # 강세장도 첫 진입 50% (D-048, D-034 변경)
    min_amount_today=0,            # 당일 거래대금 하한 없음 (D-041)
    exit_ma=5, exit_streak=2,      # 나머지 물량: 5일선 아래 2일 연속 마감 시 전량 (D-042)
    partial_frac=0.5,              # 1차 익절 비율
    be_after_take1=True,           # +10% 1차 익절 체결 후 남은 물량 손절가를 평균단가(본전)로 올림 (D-076)
)


def sma(values: list[float], n: int) -> float | None:
    if len(values) < n:
        return None
    return sum(values[-n:]) / n


@dataclass
class DailyHistory:
    """신호일 '이전'까지의 일봉 (오래된 것 → 최근 순). 오늘 봉은 포함하지 않는다."""
    closes: list[float]
    amounts: list[float]   # 거래대금(원)
    highs: list[float] = field(default_factory=list)


@dataclass
class Quote:
    """장중 현재가 스냅샷. 15:1x 에 조회한 값을 '종가'로 간주한다."""
    code: str
    name: str
    price: float
    open: float
    high: float
    low: float
    amount: float          # 오늘 누적 거래대금(원)
    marcap: float = 0.0    # 원
    tradable: bool = True  # 거래정지·관리·투자경고/위험이 아니면 True
    vi: bool = False       # VI 발동 중


@dataclass
class Signal:
    code: str
    name: str
    price: float
    strength: float        # 거래대금 / 20일 평균
    ma5: float
    ma20: float
    high: float


def check_signal(q: Quote, h: DailyHistory, p: dict = PARAMS) -> Signal | None:
    """02 문서 3절 진입 조건. 조건을 모두 만족하면 Signal, 아니면 None."""
    if len(h.closes) < 20 or len(h.amounts) < 20 or not q.tradable:
        return None
    c, o, hi, lo = q.price, q.open, q.high, q.low
    if c <= 0 or o <= 0:
        return None
    avg_amt = sum(h.amounts[-20:]) / 20
    closes_today = h.closes + [c]
    ma5, ma20 = sma(closes_today, 5), sma(closes_today, 20)
    ma20_prev = sma(h.closes, 20)
    if not (p["price_min"] <= c <= p["price_max"]):
        return None
    if q.marcap and q.marcap < p["min_marcap"]:
        return None
    if avg_amt < p["min_avg_amount"]:
        return None
    if q.amount < p["amount_mult"] * avg_amt or q.amount < p["min_amount_today"]:   # 수급
        return None
    if not (ma20 > ma20_prev):                               # 20일선 상승 중 (P1)
        return None
    if not (c > ma5 and c > ma20):                           # 두 선 위 마감
        return None
    if not (o < ma5 and o < ma20):                           # 시가는 선 아래 = 장중 돌파 (P3)
        return None
    if hi <= lo or (c - lo) / (hi - lo) < p["close_pos_min"]:  # 강한 마감
        return None
    if c / ma20 > p["max_ext"]:                              # 과열 제외
        return None
    return Signal(q.code, q.name, c, q.amount / avg_amt, ma5, ma20, hi)


def entry_block_reason(q: Quote, stop: float, p: dict = PARAMS) -> str:
    """진입 전 안전 점검 (D-035). 막아야 하면 이유, 아니면 빈 문자열."""
    if not q.tradable:
        return "종목 상태(경고·위험·단기과열·정리매매·거래정지 또는 상태 확인 실패)"
    if q.vi:
        return "VI 발동"
    if q.price <= stop:
        return "현재가가 손절가 이하"
    risk = q.price - stop
    cost = q.price * (2 * p["fee"] + p["tax"] + 2 * p["slip"])   # 매수·매도 왕복
    if cost > p["max_cost_to_risk"] * risk:
        return f"비용+밀림 {cost:,.0f}원이 주당 위험 {risk:,.0f}원의 {p['max_cost_to_risk']:.0%} 초과"
    return ""


def initial_stop(price: float, ma20: float, p: dict = PARAMS) -> float:
    """손절가: 20일선 -1% 를 기본으로 하되, 손절폭이 3~6% 사이가 되게 맞춘다."""
    return min(max(ma20 * 0.99, price * (1 - p["stop_max"])), price * (1 - p["stop_min"]))


def position_size(price: float, stop: float, equity: float, index_weak: bool,
                  p: dict = PARAMS, kospi_strong: bool = False) -> tuple[int, int]:
    """(1차 매수 수량, 추가매수 수량). 손절 시 계좌 손실이 risk_per_trade 가 되도록 역산, 종목당 1/3 상한.

    index_weak: 그 종목 시장 지수가 20일선 아래 (index_weak_scale 적용)
    kospi_strong: 코스피가 20일선 위 → strong_first_frac 로 첫 진입 (D-034)
    """
    risk_per_share = price - stop
    if risk_per_share <= 0 or price <= 0:
        return 0, 0
    target_val = min(p["risk_per_trade"] * equity / risk_per_share * price, p["max_weight"] * equity)
    if index_weak:
        target_val *= p["index_weak_scale"]
    total = int(target_val // price)
    if total < 1:
        return 0, 0
    ff = p["strong_first_frac"] if kospi_strong and p.get("strong_first_frac") is not None else p["first_frac"]
    first = max(1, round(total * ff)) if total >= 2 else total
    return first, total - first


def stop_after_add(stop: float, avg_cost: float, qty: int, equity_at_entry: float,
                   p: dict = PARAMS) -> float:
    """추가매수 후 손절가: 전체 물량 기준 손실이 risk_per_trade 를 넘지 않게 올린다 (내리지는 않음)."""
    if qty <= 0:
        return stop
    return max(stop, avg_cost - p["risk_per_trade"] * equity_at_entry / qty)


# ---- 보유 종목 판단 ----

def stop_after_take1(stop: float, avg_cost: float, p: dict = PARAMS) -> float:
    """+10% 1차 익절 체결 후 손절가: 평균단가(본전)로 올린다. 원래 손절가가 더 높으면 그대로 (D-076)."""
    if not p.get("be_after_take1"):
        return stop
    return max(stop, avg_cost)


@dataclass
class Action:
    kind: str      # "sell" | "buy"
    qty: int
    reason: str


def intraday_actions(pos: dict, price: float, is_open_check: bool, p: dict = PARAMS) -> list[Action]:
    """장중 판단 (진입 다음 날부터). pos 는 state 의 포지션 dict.

    순서는 백테스트와 같다: 갭하락 → 손절 → 불타기 → 1차 익절.
    """
    acts: list[Action] = []
    qty = pos["qty"]
    if qty <= 0:
        return acts
    if price <= pos["stop"]:
        reason = "갭하락 손절(시가)" if is_open_check else "손절"
        return [Action("sell", qty, reason)]
    if pos["days"] == 0 and pos["add_qty"] > 0 and price > pos["entry_high"]:
        acts.append(Action("buy", pos["add_qty"], "추가매수(전일 고가 돌파)"))
    if not pos["took1"] and qty > 1 and price >= pos["avg_cost"] * (1 + p["take1"]):
        acts.append(Action("sell", qty // 2, f"1차 익절 +{p['take1'] * 100:.1f}%"))
    return acts


def close_actions(pos: dict, price: float, closes_before_today: list[float],
                  exit_streak: int = PARAMS["exit_streak"]) -> tuple[list[Action], int]:
    """장 마감 무렵 판단. (행동 목록, 갱신된 5일선 아래 연속일수) 를 돌려준다."""
    closes = closes_before_today + [price]
    ma5, ma20 = sma(closes, 5), sma(closes, 20)
    qty = pos["qty"]
    if qty <= 0 or ma5 is None or ma20 is None:
        return [], pos.get("below5_streak", 0)
    if price < ma20:
        return [Action("sell", qty, "20일선 이탈 전량")], 0
    below5 = price < ma5
    streak = pos.get("below5_streak", 0) + 1 if below5 else 0
    if streak >= exit_streak:
        # 백테스트는 '5일선 이탈 일부' 매도 직후 같은 종가에 나머지를 팔기도 하는데, 결과가 같으므로 한 번에 판다.
        return [Action("sell", qty, f"5일선 아래 {exit_streak}일 마감 전량")], streak
    if below5 and not pos["took1"] and qty > 1:
        return [Action("sell", qty // 2, "5일선 이탈 50%")], streak
    return [], streak


def risk_block(equity: float, prev_close_equity: float, month_start_equity: float, peak: float,
               p: dict = PARAMS) -> tuple[bool, bool, str]:
    """(오늘 신규 매수 막기, 봇 정지, 이유). 01 문서 R1·R3·R4."""
    if peak > 0 and equity / peak - 1 <= p["mdd_stop"]:
        return True, True, f"MDD {p['mdd_stop']:.0%} 도달"
    if month_start_equity > 0 and equity / month_start_equity - 1 <= p["monthly_stop"]:
        return True, True, f"월 손실 {p['monthly_stop']:.0%} 도달"
    if prev_close_equity > 0 and equity / prev_close_equity - 1 <= p["daily_stop"]:
        return True, False, f"하루 손실 {p['daily_stop']:.0%} 도달"
    return False, False, ""
