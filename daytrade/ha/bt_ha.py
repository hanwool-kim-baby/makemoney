"""하이킨아시 매매 1분봉 백테스트 (D-058~063 기본 + review-2026-12-07 수정안 A1~B5 비교).

기본 규칙(사용자 확정):
- 후보: 09:00~10:00 사이, 1분봉 종가가 전일 종가 대비 +4% 이상 & 그 시각 상승률 상위 20 & 누적 거래대금 30억↑ & +20% 미만
        (그 순간까지의 정보만 사용 — 미래 정보 없음)
- 눌림: 후보가 된 뒤 HA 음봉 2개 이상 → HA 양봉 2개 연속 마감 → 다음 1분봉 시가 매수
- 포기선: 눌림 전에 당일 고점 대비 -3%/-5% 넘게 빠지면 그 종목은 그날 포기 (비교)
- 손절: 눌림 구간 실제 최저가 이탈 즉시 (1분봉 저가 기준)
- 매도: HA 음봉 첫 1개 마감 → 다음 1분봉 시가. 15:15 남은 물량 전량
- 수량: 1회 손실 = 계좌의 1% (손절가까지), 남은 현금까지만. 동시 종목 수 제한 없음, 같은 종목 하루 1번
- 비용: 수수료 0.015%(매수·매도), 매도세 0.20%, 체결 밀림 0.1%(매수·매도)
- 봉 단위 1분/3분 비교. 3분봉이어도 체결은 신호 직후 1분봉 시가, 손절은 1분봉으로 확인

데이터: <data>/YYYYMMDD/CODE.csv (time,open,high,low,close,volume), 전일 종가 목록 CSV(Date,Code,prev_close)
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

from daytrade.backtest_day import Bar, heikin_ashi, load_bars, resample

BASE = {
    "capital": 1_000_000,
    "risk": 0.01,
    "fee": 0.00015, "tax": 0.0020, "slip": 0.001,
    "gain": 0.04, "select_end": "100000", "top_n": 20, "min_amount": 3e9, "overheat": 0.20,
    "bar": 1,                 # 1 또는 3
    "giveup": 0.05,           # 0.03 / 0.05
    "max_trades": None,       # None=무제한, 2
    "pull_reds": 2, "confirm": 2,
    "eod": "151500",
    # ---- 수정안 (기본은 모두 꺼짐) ----
    "a1": False,  # +1% 전 음봉 무시, +1% 후 첫 음봉 절반, 나머지 VWAP 아래 마감 시
    "a1_trigger": 0.01,
    "a2": False,  # 눌림 깊이 ≥1.5% + 눌림 평균 거래량 < 직전 상승 구간 평균 거래량
    "a2_depth": 0.015,
    "a3": False,  # 손절 = 눌림 저가 -0.3%, 손절폭 1% 미만이면 1%로 수량 계산, 4% 초과면 매수 안 함
    "a3_buf": 0.003, "a3_min": 0.01, "a3_max": 0.04,
    "b1": None,   # 매수 마감 시각 예 "110000"
    "b2": False,  # 신호봉 종가 > VWAP
    "b3": None,   # 하루 손실 중단선 예 0.03
    "b4": None,   # 동시 보유 위험 합계 예 0.03
    "b5": None,   # 지수(대용 ETF) 전일 대비 이하이면 신규 매수 안 함 예 -0.01
    "b6": None,   # 그날 손절이 연속 n번이면 그날 매매 중단 (D-078) 예 2
}


@dataclass
class Sig:
    t: str          # 신호 확정 시각(봉 마감 1분봉 시각)
    code: str
    stop: float     # 실제 손절가
    risk_stop: float  # 수량 계산용 손절가


@dataclass
class Pos:
    code: str
    entry_t: str
    px: float
    qty: int
    stop: float
    risk_stop: float
    events: list = field(default_factory=list)  # [(t, frac, price, reason)] 시간순, 미리 계산
    rem: int = 0


@dataclass
class Trade:
    date: str
    code: str
    entry_t: str
    entry: float
    qty: int
    exit_t: str
    exit: float
    reason: str
    pnl: float
    ret: float


def vwap_series(bars: list[Bar]) -> list[float]:
    out, pv, vv = [], 0.0, 0.0
    for b in bars:
        pv += (b.h + b.l + b.c) / 3 * b.v
        vv += b.v
        out.append(pv / vv if vv > 0 else b.c)
    return out


def select_watch(day: dict[str, list[Bar]], prev: dict[str, float], cfg) -> dict[str, str]:
    """종목별 후보가 된 1분봉 시각. 그 시각 1분봉 종가 기준 +4%↑, 상위 N, 누적 거래대금, 과열 미만."""
    idx = {c: {b.t: b for b in bars} for c, bars in day.items()}
    times = sorted({b.t for bars in day.values() for b in bars if b.t < cfg["select_end"]})
    last: dict[str, float] = {}
    amt: dict[str, float] = {c: 0.0 for c in day}
    first: dict[str, str] = {}
    for t in times:
        for c in day:
            b = idx[c].get(t)
            if b:
                last[c] = b.c
                amt[c] += (b.h + b.l + b.c) / 3 * b.v
        ranked = sorted(((last[c] / prev[c] - 1, c) for c in last if prev.get(c)), reverse=True)
        for g, c in ranked[:cfg["top_n"]]:
            if c in first or g < cfg["gain"]:
                continue
            if g < cfg["overheat"] and amt[c] >= cfg["min_amount"]:
                first[c] = t
    return first


def stock_signals(code: str, m1: list[Bar], watch: str, prev: float, cfg) -> list[Sig]:
    """한 종목의 매수 신호들(시간순). 포기선에 걸리면 그 뒤 신호 없음."""
    bars = resample(m1, cfg["bar"])
    ha = heikin_ashi(bars)
    vw = vwap_series(bars)
    out: list[Sig] = []
    day_high = 0.0
    reds = greens = 0
    pull_low, pull_start = math.inf, None
    for i, b in enumerate(bars):
        day_high = max(day_high, b.h)
        if b.t <= watch:
            continue
        bull = ha[i][3] > ha[i][0]
        if not bull:
            if greens or reds == 0:
                reds, pull_low, pull_start = 0, math.inf, i
            greens = 0
            reds += 1
            pull_low = min(pull_low, b.l)
            if pull_low <= day_high * (1 - cfg["giveup"]):
                return out  # 그날 포기
            continue
        if reds < cfg["pull_reds"]:
            greens = 0
            reds = 0
            continue
        greens += 1
        if greens == 1:
            pull_low = min(pull_low, b.l)
        if greens < cfg["confirm"]:
            continue
        ok = b.c < prev * (1 + cfg["overheat"])
        if cfg["b1"] and b.t > cfg["b1"]:
            ok = False
        if cfg["b2"] and b.c <= vw[i]:
            ok = False
        if cfg["a2"]:
            seg = bars[pull_start:pull_start + reds]
            n = max(3, len(seg))
            rise = bars[max(0, pull_start - n):pull_start]
            hi = max(x.h for x in bars[:pull_start + reds])
            depth_ok = pull_low <= hi * (1 - cfg["a2_depth"])
            vol_ok = rise and (sum(x.v for x in seg) / len(seg)) < (sum(x.v for x in rise) / len(rise))
            ok = ok and depth_ok and bool(vol_ok)
        stop = pull_low
        risk_stop = stop
        if cfg["a3"]:
            stop = pull_low * (1 - cfg["a3_buf"])
            risk_stop = stop
            dist = 1 - stop / b.c
            if dist > cfg["a3_max"]:
                ok = False
            elif dist < cfg["a3_min"]:
                risk_stop = b.c * (1 - cfg["a3_min"])
        if ok:
            out.append(Sig(b.t, code, stop, risk_stop))
        reds = greens = 0
        pull_low, pull_start = math.inf, None
    return out


def plan_exits(m1: list[Bar], k: int, px: float, stop: float, cfg) -> list[tuple[str, float, float, str]]:
    """k번째 1분봉 시가에 매수했을 때 청산 이벤트 [(시각, 비율, 체결가, 이유)]. 포트폴리오와 무관하게 미리 계산."""
    n = cfg["bar"]
    bars = resample(m1, n)
    ha = heikin_ashi(bars)
    vw1 = vwap_series(m1)
    close_of = {b.t: i for i, b in enumerate(bars)}  # 묶음 봉이 마감되는 1분봉 시각 → 인덱스
    left, peak, events = 1.0, px, []
    halved = False
    for j in range(k, len(m1)):
        b = m1[j]
        if b.t >= cfg["eod"]:
            events.append((b.t, left, b.o, "eod"))
            return events
        if b.l <= stop:
            events.append((b.t, left, min(b.o, stop), "stop"))
            return events
        peak = max(peak, b.h)
        nxt = m1[j + 1] if j + 1 < len(m1) else None
        if nxt is None:
            break
        if cfg["a1"] and halved and b.c < vw1[j]:
            events.append((nxt.t, left, nxt.o, "vwap"))
            return events
        i = close_of.get(b.t)
        if i is None:
            continue
        red = ha[i][3] <= ha[i][0]
        if not red:
            continue
        if not cfg["a1"]:
            events.append((nxt.t, left, nxt.o, "ha_red"))
            return events
        if peak < px * (1 + cfg["a1_trigger"]) or halved:
            continue
        events.append((nxt.t, 0.5, nxt.o, "ha_red_half"))
        left, halved = 0.5, True
    last = m1[-1]
    events.append((last.t, left, last.c, "eod"))
    return events


def run_day(date: str, day: dict[str, list[Bar]], prev: dict[str, float], cash: float, cfg,
            mkt: list[tuple[str, float]] | None = None) -> tuple[float, list[Trade]]:
    watch = select_watch(day, prev, cfg)
    sigs: list[Sig] = []
    for c, t in watch.items():
        sigs += stock_signals(c, day[c], t, prev[c], cfg)
    sigs.sort(key=lambda s: (s.t, s.code))
    start = cash
    open_pos: list[Pos] = []
    trades: list[Trade] = []
    done_codes: set[str] = set()
    realized = 0.0
    n_trades = 0
    closed: list[tuple[str, bool]] = []  # (청산 시각, 손절 여부)

    def settle(until: str, inclusive: bool):
        """until 이전(또는 이하)에 일어난 청산 이벤트를 반영."""
        nonlocal cash, realized
        for p in list(open_pos):
            while p.events and (p.events[0][0] < until or (inclusive and p.events[0][0] <= until)):
                t, frac, price, reason = p.events.pop(0)
                q = p.rem if (not p.events or frac >= 0.999) else min(p.rem, int(p.qty * frac))
                sell = price * (1 - cfg["slip"])
                proceeds = q * sell * (1 - cfg["fee"] - cfg["tax"])
                cost = q * p.px * (1 + cfg["fee"])
                cash += proceeds
                realized += proceeds - cost
                p.rem -= q
                trades.append(Trade(date, p.code, p.entry_t, p.px, q, t, sell, reason,
                                    proceeds - cost, (proceeds - cost) / cost if cost else 0.0))
                if p.rem <= 0:
                    open_pos.remove(p)
                    closed.append((t, reason == "stop"))
                    break

    for s in sigs:
        if s.code in done_codes:
            continue
        m1 = day[s.code]
        k = next((j for j, b in enumerate(m1) if b.t > s.t), None)
        if k is None or m1[k].t >= cfg["eod"]:
            continue
        settle(m1[k].t, inclusive=False)
        if cfg["max_trades"] is not None and n_trades >= cfg["max_trades"]:
            break
        if cfg["b3"] is not None and realized <= -start * cfg["b3"]:
            break
        if cfg["b6"]:
            streak = 0
            for _, is_stop in sorted(closed):
                streak = streak + 1 if is_stop else 0
            if streak >= cfg["b6"]:
                break
        if cfg["b5"] is not None and mkt:
            now = [r for t_, r in mkt if t_ <= s.t]
            if now and now[-1] <= cfg["b5"]:
                continue
        o = m1[k].o
        if s.stop >= o:
            continue
        px = o * (1 + cfg["slip"])
        equity = cash + sum(p.rem * p.px for p in open_pos)
        per_risk = px - min(s.risk_stop, s.stop)
        budget = equity * cfg["risk"]
        if cfg["b4"] is not None:
            used = sum(p.rem * max(p.px - p.stop, 0) for p in open_pos)
            budget = min(budget, equity * cfg["b4"] - used)
        if budget <= 0 or per_risk <= 0:
            continue
        qty = int(min(budget / per_risk, cash / (px * (1 + cfg["fee"]))))
        if qty <= 0:
            continue
        cash -= qty * px * (1 + cfg["fee"])
        p = Pos(s.code, m1[k].t, px, qty, s.stop, s.risk_stop, plan_exits(m1, k, px, s.stop, cfg), qty)
        open_pos.append(p)
        done_codes.add(s.code)
        n_trades += 1
    settle("999999", inclusive=True)
    return cash, trades


def load_prev(path: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                out.setdefault(r["Date"].replace("-", "")[:8], {})[r["Code"].zfill(6)] = float(r["prev_close"])
            except (KeyError, ValueError):
                pass
    return out


def load_days(data: Path, prev: dict[str, dict[str, float]], start="", end="99999999",
              price_min=1000, price_max=300000):
    """(date, {code: 1분봉}, {code: prev_close}) 를 날짜순으로. 메모리 절약 위해 하나씩 생성."""
    for ddir in sorted(p for p in data.iterdir() if p.is_dir() and start <= p.name <= end):
        pc = {c: v for c, v in prev.get(ddir.name, {}).items() if price_min <= v <= price_max}
        day = {}
        for f in ddir.glob("*.csv"):
            if f.stem in pc:
                b = load_bars(f)
                if len(b) > 30:
                    day[f.stem] = b
        if day:
            yield ddir.name, day, {c: pc[c] for c in day}


def load_pickles(folder: Path, start="", end="99999999"):
    """prep_s4 결과에서 (date, {code: [Bar]}, {code: 기준가}) 와 지수 대용 등락률 {date: [(t, ret)]}."""
    import pickle
    files = sorted(Path(folder).glob("*.pkl"))
    days, mkt, prev_mc = [], {}, None
    for f in files:
        d = f.stem
        with f.open("rb") as fh:
            obj = pickle.load(fh)
        m = obj["market"].get("229200") or []
        if start <= d <= end:
            day = {c: [Bar(*x) for x in bars] for c, (base, bars) in obj["stocks"].items()}
            prev = {c: base for c, (base, _) in obj["stocks"].items()}
            if day:
                days.append((d, day, prev))
            if m and prev_mc:
                mkt[d] = [(x[0], x[4] / prev_mc - 1) for x in m]
        prev_mc = m[-1][4] if m else None  # 바로 전 거래일 종가 (빠진 날이 있으면 그 전날)
    return days, mkt


def run(days, cfg, mkt: dict | None = None) -> dict:
    cash = cfg["capital"]
    trades: list[Trade] = []
    daily = []
    for date, day, pc in days:
        cash, tr = run_day(date, day, pc, cash, cfg, (mkt or {}).get(date))
        trades += tr
        daily.append((date, cash))
    return summarize(cfg["capital"], daily, trades)


def summarize(cap: float, daily, trades: list[Trade]) -> dict:
    peak, mdd = cap, 0.0
    for _, e in daily:
        peak = max(peak, e)
        mdd = min(mdd, e / peak - 1)
    # 포지션 단위 손익(분할 매도 합침)
    pos: dict[tuple, float] = {}
    cost: dict[tuple, float] = {}
    for t in trades:
        key = (t.date, t.code, t.entry_t)
        pos[key] = pos.get(key, 0) + t.pnl
        cost[key] = cost.get(key, 0) + t.qty * t.entry
    rets = [pos[k] / cost[k] for k in pos if cost[k]]
    wins = [r for r in rets if r > 0]
    loss = [r for r in rets if r <= 0]
    aw = sum(wins) / len(wins) if wins else 0.0
    al = sum(loss) / len(loss) if loss else 0.0
    end = daily[-1][1] if daily else cap
    months: dict[str, float] = {}
    prev_e = cap
    for d, e in daily:
        months[d[:6]] = months.get(d[:6], 0) + (e - prev_e)
        prev_e = e
    return {"return": end / cap - 1, "trades": len(rets), "win_rate": len(wins) / len(rets) if rets else 0.0,
            "avg_win": aw, "avg_loss": al, "payoff": aw / -al if al else float("nan"),
            "expect": sum(rets) / len(rets) if rets else 0.0, "mdd": mdd,
            "loss_months": sum(1 for v in months.values() if v < 0), "months": len(months),
            "_trades": trades, "_daily": daily}
