"""단타매매프로그램 1분봉 백테스트 (90분 매매법 · 하이킨아시).

규칙 숫자는 모두 CFG 에 있고, 값은 사용자가 확정한 초기값(decisions D-036, D-038)이다.
"비교" 항목은 experiments 에서 CFG 를 바꿔 돌린다. 숫자를 바꿀 때는 사용자 확인 후 decisions.md 에 기록.

사용:
    python -m daytrade.backtest_day --data data/minutes --strategy n90
    python -m daytrade.backtest_day --data data/minutes --strategy ha

가정(실전보다 유리해질 수 있는 부분은 보수적으로):
- 신호는 1분봉 **마감** 기준, 체결은 **다음 1분봉 시가** (+슬리피지)
- 손절은 봉 안에서 저가가 손절가에 닿으면 손절가로 체결(시가가 이미 아래면 시가)
- 한 봉에서 손절과 다른 신호가 겹치면 손절을 먼저 본다
- 호가단위·체결 수량 부족은 반영하지 않음 (슬리피지로 대신)
"""
from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import strategies2 as S2

CFG = {
    # 공통 (D-036, D-038)
    "capital": 1_000_000,       # C2 단타 별도 100만원
    "risk_per_trade": 0.01,     # C4 1회 최대 손실 = 계좌의 1%
    "max_positions": 1,         # C3 동시 보유 1종목
    "day_loss_limit": 0.03,     # C5 하루 -3% 이면 중단
    "day_max_stops": 3,         # C5 손절 3회면 중단
    "day_max_trades": 5,        # C6 하루 최대 5회
    "eod_exit": "151500",       # C1 15:15 전량 청산
    "fee": 0.00015,             # C8 수수료(매수·매도 각각)
    "tax": 0.0020,              # C8 거래세(매도)
    "slippage": 0.001,          # C8 슬리피지(매수·매도 각각)
    # 90분 매매법 (N1~N7)
    "n90_end": "103000",        # N1 09:00~10:30 신호만
    "n90_drop": 0.05,           # N2 시초가 대비 이탈폭 (비교: 0.03/0.05/0.07/0.10)
    "n90_ref": "prev",          # N4 직전 고점: prev=직전 1분봉 고가, n5=최근 5분 최고가
    "n90_stop": "signal_low",   # N6 손절: signal_low=신호봉 저가, day_low=당일 저가
    "n90_bigrise": 0.02,        # N7 "크게 오른 뒤" = 매수가 대비 (비교: 0.02/0.03)
    # 하이킨아시 (H1~H8)
    "ha_min_gain": 0.04,        # H1 전일 대비 +4% 이상
    "ha_top_n": 10,             # H1 상승률 상위 10종목
    "ha_select_end": "100000",  # H2 10:00 까지 고른 종목
    "ha_min_pullback": 1,       # H4 HA 음봉 1개 이상 눌림
    "ha_confirm": 2,            # H5 HA 양봉 2개 연속
    "ha_overheat": 0.20,        # H8 전일 대비 +20% 이상이면 매수 안 함
    "ha_stop": True,            # H7 눌림 최저가 이탈 시 손절
    "ha_exit_reds": 1,          # 비교①: HA 음봉 몇 개 연속에 매도 (원문 1)
    "ha_min_profit": 0.0,       # 비교②: 고가가 매수가 +x% 찍기 전에는 HA 음봉 매도 무시 (0=원문)
    "n90_stop_buf": 0.0,        # 비교④: 손절가를 x% 더 아래로 (여유)
    "mkt_drop_skip": None,      # 비교⑤: 신호 시점 KODEX 200 이 전일 종가 대비 x 이하(예 -0.01)면 매수 안 함
    # 종목 선별 조건 후보 (2026-12-06 조건 추가 연구, 모두 비교용 · None=사용 안 함)
    # 미래 정보 차단: 후보 목록이 "그날 하루 결과(거래대금 300억↑, +4% 또는 시초가 -3%)"로 뽑혔기 때문에,
    # 신호 시점까지 그 조건을 이미 만족한 종목만 매수 (True 권장, 2026-12-06 추가)
    "causal": True,
    "causal_amount": 3e10,
    "f_vol_mult": None,         # 신호봉 거래량 ≥ 직전 20봉 평균의 x배
    "f_vwap": False,            # 신호봉 종가가 당일 VWAP(거래량 가중 평균가) 위
    "f_prev_ret_min": None,     # 전일 등락률(%) ≥ x
    "f_start": None,            # 이 시각 이후 신호만 (예 "093000")
    "f_gap_min": None,          # 시가 갭(시가/전일종가-1) ≥ x
    "f_gap_max": None,          # 시가 갭 ≤ x
    **S2.ORB_VWAP_EMA_CFG,
    "u_price_min": 1000,        # 90분 매매법 주가 범위 (D-051)
    "u_price_max": 300000,
    "u_macd": None,             # "signal": MACD선>신호선 (D-053), "zero": MACD선>0
    "bar_minutes": 1,           # H3 봉 단위 (1분봉 기본, 3·5분 비교용)
}


@dataclass
class Bar:
    t: str
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass
class Signal:
    t: str            # 신호봉 시각 (체결은 다음 봉)
    code: str
    stop: float
    kind: str
    meta: dict = field(default_factory=dict)


@dataclass
class Trade:
    date: str
    code: str
    strategy: str
    entry_t: str
    entry: float
    qty: int
    stop: float
    exit_t: str = ""
    exit: float = 0.0
    reason: str = ""
    pnl: float = 0.0
    ret: float = 0.0


def load_bars(path: Path) -> list[Bar]:
    out = []
    with path.open() as f:
        for r in csv.DictReader(f):
            try:
                b = Bar(r["time"], float(r["open"]), float(r["high"]), float(r["low"]),
                        float(r["close"]), float(r["volume"] or 0))
            except (TypeError, ValueError):
                continue
            if b.o > 0 and b.h > 0 and b.l > 0 and b.c > 0 and "090000" <= b.t <= "153000":
                out.append(b)
    out.sort(key=lambda b: b.t)
    return out


def resample(bars: list[Bar], n: int) -> list[Bar]:
    """1분봉 → n분봉 (09:00 기준으로 묶음). 시각은 묶음의 마지막 1분봉 시각 = 그 봉이 마감되는 시점."""
    if n <= 1:
        return bars
    groups: dict[int, list[Bar]] = {}
    for b in bars:
        m = (int(b.t[:2]) - 9) * 60 + int(b.t[2:4])
        groups.setdefault(m // n, []).append(b)
    out = []
    for k in sorted(groups):
        g = groups[k]
        out.append(Bar(g[-1].t, g[0].o, max(x.h for x in g), min(x.l for x in g), g[-1].c, sum(x.v for x in g)))
    return out


def heikin_ashi(bars: list[Bar]) -> list[tuple[float, float, float, float]]:
    """(ha_open, ha_high, ha_low, ha_close) 목록."""
    res = []
    for i, b in enumerate(bars):
        hc = (b.o + b.h + b.l + b.c) / 4
        ho = (b.o + b.c) / 2 if i == 0 else (res[-1][0] + res[-1][3]) / 2
        res.append((ho, max(b.h, ho, hc), min(b.l, ho, hc), hc))
    return res


# ---------------- 신호 ----------------

def n90_signals(code: str, bars: list[Bar], cfg=CFG) -> list[Signal]:
    """90분 매매법 매수 신호 (시초가 대비 큰 이탈 후, 직전보다 큰 양봉이 직전 고점 돌파 마감)."""
    if len(bars) < 3:
        return []
    day_open = bars[0].o
    low_so_far = math.inf
    out = []
    for i, b in enumerate(bars):
        low_so_far = min(low_so_far, b.l)
        if b.t >= cfg["n90_end"] or i == 0:
            continue
        if low_so_far > day_open * (1 - cfg["n90_drop"]):
            continue
        p = bars[i - 1]
        body, pbody = b.c - b.o, abs(p.c - p.o)
        if body <= 0 or body <= pbody:
            continue
        ref = p.h if cfg["n90_ref"] == "prev" else max(x.h for x in bars[max(0, i - 5):i])
        if b.c <= ref:
            continue
        stop = (b.l if cfg["n90_stop"] == "signal_low" else low_so_far) * (1 - cfg["n90_stop_buf"])
        out.append(Signal(b.t, code, stop, "n90"))
    return out


def n90_exit(bars: list[Bar], i: int, entry: float, peak: float, cfg=CFG) -> bool:
    """크게 오른 뒤(고가가 매수가 +bigrise 이상 찍은 뒤) 직전보다 큰 음봉이 직전 저점을 깨고 마감."""
    if peak < entry * (1 + cfg["n90_bigrise"]) or i == 0:
        return False
    b, p = bars[i], bars[i - 1]
    body = b.o - b.c
    return body > 0 and body > abs(p.c - p.o) and b.c < p.l


def ha_watch_times(day: dict[str, list[Bar]], prev_close: dict[str, float], cfg=CFG) -> dict[str, str]:
    """종목별로 "상승률 상위 N + 전일 대비 +4%↑" 에 처음 든 시각 (select_end 이전만)."""
    idx = {c: {b.t: b for b in bars} for c, bars in day.items()}
    times = sorted({b.t for bars in day.values() for b in bars if b.t < cfg["ha_select_end"]})
    last: dict[str, float] = {}
    first: dict[str, str] = {}
    for t in times:
        for c in day:
            b = idx[c].get(t)
            if b:
                last[c] = b.c
        ranked = sorted((last[c] / prev_close[c] - 1, c) for c in last if prev_close.get(c))
        top = [c for g, c in reversed(ranked) if g >= cfg["ha_min_gain"]][:cfg["ha_top_n"]]
        for c in top:
            first.setdefault(c, t)
    return first


def ha_signals(code: str, bars: list[Bar], watch_from: str, prev: float, cfg=CFG) -> list[Signal]:
    """감시 시작 후 HA 음봉(눌림) → HA 양봉 연속 확인 시 매수."""
    ha = heikin_ashi(bars)
    out = []
    reds = greens = 0
    pull_low = math.inf
    for i, b in enumerate(bars):
        if b.t <= watch_from:
            continue
        bull = ha[i][3] > ha[i][0]
        if not bull:
            if greens:            # 눌림이 새로 시작
                reds, pull_low = 0, math.inf
            greens = 0
            reds += 1
            pull_low = min(pull_low, b.l)
            continue
        if reds >= cfg["ha_min_pullback"]:
            greens += 1
            pull_low = min(pull_low, b.l) if greens == 1 else pull_low
            if greens == cfg["ha_confirm"]:
                if b.c < prev * (1 + cfg["ha_overheat"]):
                    out.append(Signal(b.t, code, pull_low if cfg["ha_stop"] else 0.0, "ha"))
                reds, greens, pull_low = 0, 0, math.inf
        else:
            greens = 0
    return out


def ha_exit(ha, i: int, n: int = 1) -> bool:
    """최근 n개 HA 봉이 모두 음봉."""
    return i + 1 >= n and all(ha[j][3] <= ha[j][0] for j in range(i - n + 1, i + 1))


# ---------------- 하루 실행 ----------------

@dataclass
class Account:
    cash: float
    trades: list[Trade] = field(default_factory=list)


def passes_filters(s: Signal, bars: list[Bar], prev: float | None, info: dict, cfg=CFG) -> bool:
    i = next((j for j, b in enumerate(bars) if b.t == s.t), None)
    if i is None:
        return False
    b = bars[i]
    if cfg.get("causal") and prev:
        upto = bars[:i + 1]
        value = sum((x.h + x.l + x.c) / 3 * x.v for x in upto)
        hi, lo = max(x.h for x in upto), min(x.l for x in upto)
        qualified = hi >= prev * 1.04 or lo <= bars[0].o * 0.97
        if value < cfg["causal_amount"] or not qualified:
            return False
    if cfg["f_start"] and s.t < cfg["f_start"]:
        return False
    if cfg["f_vol_mult"]:
        past = [x.v for x in bars[max(0, i - 20):i]]
        if not past or b.v < cfg["f_vol_mult"] * (sum(past) / len(past)):
            return False
    if cfg["f_vwap"]:
        pv = sum((x.h + x.l + x.c) / 3 * x.v for x in bars[:i + 1])
        vv = sum(x.v for x in bars[:i + 1])
        if vv <= 0 or b.c <= pv / vv:
            return False
    if cfg["f_prev_ret_min"] is not None:
        r = info.get("prev_ret")
        if r is None or r != r or r < cfg["f_prev_ret_min"]:
            return False
    if (cfg["f_gap_min"] is not None or cfg["f_gap_max"] is not None) and prev:
        gap = bars[0].o / prev - 1
        if cfg["f_gap_min"] is not None and gap < cfg["f_gap_min"]:
            return False
        if cfg["f_gap_max"] is not None and gap > cfg["f_gap_max"]:
            return False
    return True


def run_day(date: str, day: dict[str, list[Bar]], prev_close: dict[str, float], strategy: str,
            acct: Account, cfg=CFG, mkt: list[tuple[str, float]] | None = None,
            info: dict[str, dict] | None = None) -> None:
    info = info or {}
    sigs: list[Signal] = []
    if strategy in ("n90", "both"):
        for c, bars in day.items():
            sigs += n90_signals(c, bars, cfg)
    if strategy in ("ha", "both"):
        first = ha_watch_times(day, prev_close, cfg)
        for c, t in first.items():
            sigs += ha_signals(c, day[c], t, prev_close[c], cfg)
    for c, bars in day.items():
        if strategy == "orb":
            sigs += S2.orb_signals(c, bars, cfg, Signal)
        elif strategy == "vb":
            sigs += S2.vb_signals(c, bars, info.get(c, {}), cfg, Signal)
        elif strategy == "vwap":
            sigs += S2.vwap_signals(c, bars, prev_close.get(c), cfg, Signal)
        elif strategy == "ema":
            sigs += S2.ema_signals(c, bars, cfg, Signal)
    sigs.sort(key=lambda s: (s.t, s.code))
    start_equity = acct.cash
    stops = n_trades = 0
    busy_until = ""
    for s in sigs:
        if s.t < busy_until or s.t >= cfg["eod_exit"]:
            continue
        if n_trades >= cfg["day_max_trades"] or stops >= cfg["day_max_stops"]:
            break
        if acct.cash <= start_equity * (1 - cfg["day_loss_limit"]):
            break
        if not passes_filters(s, day[s.code], prev_close.get(s.code), info.get(s.code, {}), cfg):
            continue
        if cfg["mkt_drop_skip"] is not None and mkt:
            now = [r for t_, r in mkt if t_ <= s.t]
            if now and now[-1] <= cfg["mkt_drop_skip"]:
                continue
        bars = day[s.code]
        k = next((j for j, b in enumerate(bars) if b.t > s.t), None)
        if k is None or bars[k].t >= cfg["eod_exit"]:
            continue
        px = bars[k].o * (1 + cfg["slippage"])
        risk = px - s.stop  # 손절 없는 신호(변동성 돌파 원래 방식)는 계좌 100% 투입
        if s.stop > 0 and s.stop >= bars[k].o:
            continue  # 다음 봉 시가가 이미 손절가 아래 → 매수 안 함
        cap_qty = acct.cash / (px * (1 + cfg["fee"]))
        qty = int(min(acct.cash * cfg["risk_per_trade"] / risk, cap_qty) if s.stop > 0 else cap_qty)
        if qty <= 0:
            continue
        tr = Trade(date, s.code, s.kind, bars[k].t, px, qty, s.stop)
        ha = heikin_ashi(bars) if s.kind == "ha" else None
        cache: dict = {}
        peak = px
        exit_px, exit_t, reason = None, "", ""
        for j in range(k, len(bars)):
            b = bars[j]
            if b.t >= cfg["eod_exit"]:
                exit_px, exit_t, reason = b.o, b.t, "eod"
                break
            if s.stop > 0 and b.l <= s.stop:
                exit_px, exit_t, reason = min(b.o, s.stop), b.t, "stop"
                break
            peak = max(peak, b.h)
            if s.kind == "n90":
                hit = n90_exit(bars, j, px, peak, cfg)
            elif s.kind in ("orb", "vb", "vwap", "ema"):
                hit = S2.exit_hit(s.kind, bars, j, px, s.stop, cfg, cache)
            else:
                hit = peak >= px * (1 + cfg["ha_min_profit"]) and ha_exit(ha, j, cfg["ha_exit_reds"])
            if hit and j + 1 < len(bars):
                exit_px, exit_t, reason = bars[j + 1].o, bars[j + 1].t, "signal"
                break
        if exit_px is None:
            exit_px, exit_t, reason = bars[-1].c, bars[-1].t, "eod"
        sell = exit_px * (1 - cfg["slippage"])
        pnl = qty * (sell * (1 - cfg["fee"] - cfg["tax"]) - px * (1 + cfg["fee"]))
        tr.exit, tr.exit_t, tr.reason, tr.pnl = sell, exit_t, reason, pnl
        tr.ret = pnl / (qty * px)
        acct.cash += pnl
        acct.trades.append(tr)
        n_trades += 1
        stops += reason == "stop"
        busy_until = exit_t


def load_candidates(path: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            out.setdefault(r["Date"], {})[r["Code"]] = float(r["prev_close"])
    return out


def load_info(path: Path) -> dict[str, dict[str, dict]]:
    out: dict[str, dict[str, dict]] = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            try:
                pr = float(r.get("prev_ret") or "nan")
            except ValueError:
                pr = float("nan")
            def f(k):
                try:
                    return float(r.get(k) or "nan")
                except ValueError:
                    return float("nan")
            out.setdefault(r["Date"], {})[r["Code"]] = {"prev_ret": pr, "prev_high": f("prev_high"),
                                                         "prev_low": f("prev_low")}
    return out


def load_market(market_dir: Path | None, code: str = "069500") -> dict[str, list[tuple[str, float]]]:
    """{날짜: [(시각, 전일 종가 대비 등락률)]}. 전날 파일이 있어야 계산됨."""
    if not market_dir or not market_dir.exists():
        return {}
    out, prev_close = {}, None
    for ddir in sorted(p for p in market_dir.iterdir() if p.is_dir()):
        f = ddir / f"{code}.csv"
        if not f.exists():
            prev_close = None
            continue
        bars = load_bars(f)
        if bars and prev_close:
            out[ddir.name] = [(b.t, b.c / prev_close - 1) for b in bars]
        prev_close = bars[-1].c if bars else None
    return out


def run(data_dir: Path, strategy: str, cfg=CFG, market: dict[str, list[tuple[str, float]]] | None = None) -> Account:
    cands = load_candidates(Path(__file__).resolve().parent / "candidates.csv")
    infos = load_info(Path(__file__).resolve().parent / "candidates.csv")
    acct = Account(cfg["capital"])
    for ddir in sorted(p for p in data_dir.iterdir() if p.is_dir()):
        date = ddir.name
        mkt = (market or {}).get(date)
        prev = cands.get(date, {})
        day = {f.stem: load_bars(f) for f in ddir.glob("*.csv") if f.stem in prev}
        day = {c: resample(b, cfg["bar_minutes"]) for c, b in day.items() if len(b) > 30}
        if day:
            run_day(date, day, prev, strategy, acct, cfg, mkt, infos.get(date, {}))
    return acct


def summary(acct: Account, cfg=CFG) -> dict:
    t = acct.trades
    wins = [x for x in t if x.pnl > 0]
    loss = [x for x in t if x.pnl <= 0]
    eq, peak, mdd = cfg["capital"], cfg["capital"], 0.0
    for x in t:
        eq += x.pnl
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    avg_w = sum(x.ret for x in wins) / len(wins) if wins else 0.0
    avg_l = sum(x.ret for x in loss) / len(loss) if loss else 0.0
    return {"trades": len(t), "return": acct.cash / cfg["capital"] - 1, "win_rate": len(wins) / len(t) if t else 0.0,
            "avg_win": avg_w, "avg_loss": avg_l, "payoff": (avg_w / -avg_l) if avg_l else float("nan"), "mdd": mdd}


def run_list(data_dir: Path, strategy: str, list_path: Path, cfg=CFG,
             market: dict[str, list[tuple[str, float]]] | None = None) -> Account:
    """장 전에 정해진 종목 목록(예: 전일 거래대금 상위 50)으로 실행. 목록이 장 전 정보라 causal 검사는 끔.

    cfg 키: u_price_min/u_price_max (전일 종가), u_macd ("signal"=MACD선>신호선, "zero"=MACD선>0, None)
    """
    cfg = {**cfg, "causal": False}
    uni: dict[str, dict[str, dict]] = {}
    with list_path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            pc = float(r["prev_close"])
            if not (cfg.get("u_price_min", 0) <= pc <= cfg.get("u_price_max", 1e12)):
                continue
            m = cfg.get("u_macd")
            if m == "signal" and r.get("macd_gt_signal") != "1":
                continue
            if m == "zero" and r.get("macd_gt_zero") != "1":
                continue
            fl = lambda k: float(r[k]) if r.get(k) not in (None, "") else float("nan")
            uni.setdefault(r["Date"], {})[r["Code"]] = {"prev_close": pc, "prev_ret": fl("prev_ret"),
                                                        "prev_high": fl("prev_high"), "prev_low": fl("prev_low")}
    acct = Account(cfg["capital"])
    for date in sorted(uni):
        ddir = data_dir / date
        if not ddir.is_dir():
            continue
        codes = uni[date]
        day = {}
        for c in codes:
            fp = ddir / f"{c}.csv"
            if fp.exists():
                b = load_bars(fp)
                if len(b) > 30:
                    day[c] = resample(b, cfg["bar_minutes"])
        if day:
            prev = {c: codes[c]["prev_close"] for c in day}
            run_day(date, day, prev, strategy, acct, cfg, (market or {}).get(date), codes)
    return acct


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/minutes")
    ap.add_argument("--strategy", choices=["n90", "ha", "both", "orb", "vb", "vwap", "ema"], default="both")
    a = ap.parse_args(argv)
    acct = run(Path(a.data), a.strategy)
    s = summary(acct)
    print({k: round(v, 4) if isinstance(v, float) else v for k, v in s.items()})


if __name__ == "__main__":
    main()
