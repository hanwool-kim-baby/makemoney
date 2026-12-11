"""유명 단타 기법 4종 (2026-12-06 사용자 요청: 논문·GitHub에서 유명한 기법을 백테스트).

모든 숫자는 비교용 추천값이며 backtest_day.CFG 의 키로 바꿔 돌린다. 확정은 사용자가 한다.

1. orb  : 시가 범위 돌파 (Opening Range Breakout). 첫 N분 고가를 종가로 돌파하면 매수, 범위 저가 손절,
          목표 R배수 도달 또는 장 마감 청산. (Zarattini·Aziz, "Can Day Trading Really Be Profitable?")
2. vb   : 변동성 돌파 (래리 윌리엄스). 시가 + 전일(고가-저가)×k 돌파 시 매수, 장 마감 청산.
3. vwap : VWAP 눌림목. 장 초반 +x% 오른 종목이 VWAP 아래로 눌렸다가 VWAP 위 양봉 마감 → 매수,
          눌림 저점 손절, VWAP 아래 마감 시 매도.
4. ema  : 지수이동평균(9·20) 정배열 눌림. EMA9>EMA20, EMA20 상승 중, 저가가 EMA9 터치 후 양봉 마감 → 매수,
          신호봉 저가 손절, EMA20 아래 마감 시 매도.
"""
from __future__ import annotations

ORB_VWAP_EMA_CFG = {
    "orb_minutes": 15,          # 시가 범위 시간(분): 비교 5/15/30
    "orb_green_only": False,    # 첫 범위가 양봉(종가>시가)일 때만 (논문 방식)
    "orb_target_r": None,       # 목표 = 손절폭의 x배 (None=장 마감까지)
    "orb_last_entry": "113000", # 이 시각 이후 돌파는 매수 안 함
    "vb_k": 0.5,                # 변동성 돌파 k: 비교 0.3/0.5/0.7
    "vb_stop": "none",          # none=손절 없음(원래 방식, 계좌 100% 투입) / open=시가 이탈 손절
    "vwap_min_gain": 0.04,      # VWAP 눌림목 대상: 전일 대비 +4% 이상 오른 적 있음
    "vwap_last_entry": "140000",
    "ema_fast": 9,
    "ema_slow": 20,
    "ema_last_entry": "140000",
}


def _vwap(bars):
    out, pv, vv = [], 0.0, 0.0
    for b in bars:
        pv += (b.h + b.l + b.c) / 3 * b.v
        vv += b.v
        out.append(pv / vv if vv else b.c)
    return out


def _ema(vals, n):
    a, out = 2 / (n + 1), []
    for i, v in enumerate(vals):
        out.append(v if i == 0 else a * v + (1 - a) * out[-1])
    return out


def _minutes(t: str) -> int:
    return (int(t[:2]) - 9) * 60 + int(t[2:4])


def orb_signals(code, bars, cfg, Signal):
    n = cfg["orb_minutes"]
    rng = [b for b in bars if _minutes(b.t) < n]
    if not rng:
        return []
    hi, lo = max(b.h for b in rng), min(b.l for b in rng)
    if cfg["orb_green_only"] and rng[-1].c <= rng[0].o:
        return []
    for b in bars[len(rng):]:
        if b.t >= cfg["orb_last_entry"]:
            break
        if b.c > hi:
            s = Signal(b.t, code, lo, "orb")
            s.meta = {"target": None if not cfg["orb_target_r"] else None, "risk_ref": hi - lo}
            return [s]
    return []


def vb_signals(code, bars, info, cfg, Signal):
    ph, pl = info.get("prev_high"), info.get("prev_low")
    if not ph or not pl or ph != ph or pl != pl or not bars:
        return []
    target = bars[0].o + (ph - pl) * cfg["vb_k"]
    for b in bars:
        if b.t >= cfg["eod_exit"]:
            break
        if b.c > target:
            stop = bars[0].o if cfg["vb_stop"] == "open" else 0.0
            return [Signal(b.t, code, stop, "vb")]
    return []


def vwap_signals(code, bars, prev, cfg, Signal):
    if not prev:
        return []
    vw = _vwap(bars)
    hot = False
    below_low = None
    out = []
    for i, b in enumerate(bars):
        if b.t >= cfg["vwap_last_entry"]:
            break
        if b.h >= prev * (1 + cfg["vwap_min_gain"]):
            hot = True
        if not hot:
            continue
        if b.l < vw[i]:
            below_low = b.l if below_low is None else min(below_low, b.l)
        if below_low is not None and b.c > vw[i] and b.c > b.o and i > 0 and bars[i - 1].c <= vw[i - 1]:
            out.append(Signal(b.t, code, below_low, "vwap"))
            below_low = None
    return out


def ema_signals(code, bars, cfg, Signal):
    closes = [b.c for b in bars]
    f, s_ = _ema(closes, cfg["ema_fast"]), _ema(closes, cfg["ema_slow"])
    out = []
    for i, b in enumerate(bars):
        if i < cfg["ema_slow"] or b.t >= cfg["ema_last_entry"]:
            continue
        if f[i] > s_[i] and s_[i] > s_[i - 3] and b.l <= f[i] and b.c > f[i] and b.c > b.o:
            out.append(Signal(b.t, code, b.l, "ema"))
    return out


def exit_hit(kind, bars, j, entry, stop, cfg, cache) -> bool:
    """신호 청산 여부 (마감 기준, 다음 봉 시가 체결)."""
    b = bars[j]
    if kind == "orb":
        r = cfg["orb_target_r"]
        return bool(r) and stop > 0 and b.c >= entry + r * (entry - stop)
    if kind == "vb":
        return False
    if kind == "vwap":
        vw = cache.setdefault("vwap", _vwap(bars))
        return b.c < vw[j]
    if kind == "ema":
        s_ = cache.setdefault("ema_slow", _ema([x.c for x in bars], cfg["ema_slow"]))
        return b.c < s_[j]
    return False
