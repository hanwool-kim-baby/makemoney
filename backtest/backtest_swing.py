"""수급주 1~3일 스윙 백테스트 (docs/02-trading-criteria.md 기본안).

일봉 기준 이벤트 방식 시뮬레이션. 분할진입(50%+50% 불타기), 분할익절, 손절가 이동, 계좌 손실 한도를
vectorbt 기본 기능으로 표현하기 어려워 pandas 루프로 구현했다. (지표 계산·다중 조건 비교는 vectorbt로 확장 가능)

사용: python backtest_swing.py <panel.pkl> <ks11.csv> <kq11.csv> <start> <end> [--no-open-filter] [--capital 1000000]
"""
import sys, argparse, math, numpy as np, pandas as pd

# ---- 매매기준 (모두 초기값, D-014) ----
CFG = dict(
    capital=1_000_000,
    max_positions=5, max_weight=1 / 5, risk_per_trade=0.03,  # D-048: 5종목·1/5, D-030: 1회 손실 3%
    min_marcap=1000e8, min_avg_amount=50e8,  # D-048: 평균 거래대금 50억
    price_min=1_000, price_max=300_000,
    amount_mult=2.0,               # 수급: 당일 거래대금 >= 20일 평균 x2
    stop_min=0.03, stop_max=0.06,  # 손절폭 3~6% (20일선 기준으로 그 사이에서 결정, D-043)
    take1=0.10,                    # 1차 익절 +10%에 절반 (D-042)
    index_weak_scale=0.0,          # 지수 20일선 아래면 신규 매수 안 함 (D-040)
    daily_stop=-0.05, monthly_stop=-0.10, mdd_stop=-0.20,
    fee=0.00015, tax=0.0020, slip=0.001,
    open_filter=True,              # 시가 조건: 시가가 5·20일선 아래
    # ---- 승률 개선 실험용 (None/False = 사용 안 함) ----
    close_pos_min=0.8,             # 강한 마감: (종가-저가)/(고가-저가) >= 값 (D-048)
    max_ext=1.20,                  # 과열 제외: 종가/20일선 <= 값 (D-048)
    first_frac=0.5,                # 1차 진입 비율
    ignore_risk_cap=False,         # True면 1회 손실 2% 상한 대신 종목당 최대 비중만 적용
    day_ret_max=None,              # 신호일 상승률 상한 (예: 0.15)
    day_ret_min=None,              # 신호일 상승률 하한
    ma60_filter=False,             # 종가 > 60일선
    entry_mode="close",            # close: 신호일 종가 매수 / nextday: 다음 날 신호일 고가 돌파 시 매수
    rs_min=None,                   # 강한 종목: 20일 수익률 >= 값
    near_high=None,                # 강한 종목: 종가 >= 60일 최고가 x 값
    min_amount_today=None,         # 당일 거래대금 하한 없음 (D-041, 300억 → 없앰)
    partial_frac=0.5,              # 1차 익절 때 파는 비율
    exit_ma=5,                     # 나머지 청산 기준 이동평균 (5 또는 10)
    exit_streak=2,                 # 이동평균 아래 N일 연속 마감 시 청산 (D-042: 2일)
    trail_pct=None,                # 나머지 물량: 보유 중 최고 종가 대비 -값 하락 시 청산
    entry_types=("cross",),        # cross: 5·20일선 장중 돌파 / pullback: 수급 후 눌림목 반등 / highbreak: 20일 고점 장중 돌파
    pb_lookback=10,                # pullback: 최근 N일 안에 수급 급증(거래대금 2배+300억)이 있었어야 함
    take1_atr=None,                # 1차 익절 목표 = max(take1, 값 x 20일 평균 일중변동폭%)
    strong_take1=None,             # 지수 강세(코스피 20일선 위)일 때 1차 익절 목표
    strong_first_frac=0.5,         # 강세장도 1차 진입 50% (D-048, D-034 변경)
    partial_on_ma5=True,           # 5일선 이탈 시 1차 일부 매도 사용 여부
    # ---- 긴 과거 기간 검증용 (run_long_backtest.py에서 켬) ----
    tax_by_date=False,             # True면 매도 시점의 실제 증권거래세율(연도별) 적용, False면 tax 고정
    macd_fast=12, macd_slow=26, macd_signal=9,  # MACD 설정 (사용자 제안 12·26·9)
    macd_entry=False,              # True면 신호일 MACD > 시그널선인 종목만 매수
    macd_exit=False,               # True면 보유 중 MACD가 시그널선 아래로 내려간 날 종가 전량 매도
    vp_window=None,                # 매물대 돌파 불타기: 매물대를 볼 기간(일). None이면 사용 안 함 (D-048로 없앰, 시험값 60)
    vp_heavy=0.15,                 # (D-044: 15%) 진한 매물대: 20칸 중 한 칸 거래대금 비중 >= 값, "max"면 가장 두꺼운 칸 하나
    vp_bins=20,
    vp_vol=2.0,                    # 돌파 날 거래대금 >= 20일 평균 x 값
    vp_add="within",               # (D-044: within) 추가 물량: half=처음 목표의 50% / full=100% / within=처음 목표 안에서 모자란 만큼
    gap_max=None, be_after_take1=True,  # D-076 익절 후 본전 손절
    rank_by="amt", idx_ma=20, idx_rising=False, eq_ma=None, eq_scale=0.0,
    warn_proxy=False,              # True면 투자경고 지정 요건(5일 +60% 또는 15일 +100%)을 최근 10일 안에 충족한 종목 제외
)

# 증권거래세+농특세 합계 (코스피·코스닥 동일), 시작일 기준
TAX_SCHEDULE = [("1900-01-01", 0.0030), ("2019-06-03", 0.0025), ("2021-01-01", 0.0023),
                ("2023-01-01", 0.0020), ("2024-01-01", 0.0018), ("2025-01-01", 0.0015), ("2026-01-01", 0.0020)]


def tax_rate(date):
    if not CFG["tax_by_date"]:
        return CFG["tax"]
    r = CFG["tax"]
    for d0, v in TAX_SCHEDULE:
        if date >= pd.Timestamp(d0):
            r = v
    return r


def tick_round(p):
    return p  # 단순화: 호가 단위 무시


def prepare(panel, start, end):
    P = panel["P"]; meta = panel["meta"]
    C, O, H, L, A, M = (P[k] for k in ["Close", "Open", "High", "Low", "Amount", "Marcap"])
    C = C.where(C > 0)
    # 거래가 없던 날 등 시가/고가/저가가 0으로 기록된 경우 종가로 대체
    O = O.where(O > 0).fillna(C); H = H.where(H > 0).fillna(pd.concat([O, C]).groupby(level=0).max())
    L = L.where(L > 0).fillna(pd.concat([O, C]).groupby(level=0).min())
    ma5 = C.rolling(5).mean(); ma20 = C.rolling(20).mean()
    avg_amt = A.shift(1).rolling(20).mean()
    ca_recent = P["CorpAction"].rolling(25, min_periods=1).max()
    dept = panel["dept"].reindex(index=C.index, columns=C.columns)
    names = meta["Name"].reindex(C.columns).fillna("")
    market = meta["Market"].reindex(C.columns).fillna("")
    static_ok = (market.isin(["KOSPI", "KOSDAQ"]) & pd.Series(C.columns.str.endswith("0"), index=C.columns)
                 & ~names.str.contains("스팩|SPAC"))
    bad_dept = dept.fillna("").apply(lambda s: s.str.contains("관리|SPAC|투자주의환기"))
    universe = ((M >= CFG["min_marcap"]) & (avg_amt >= CFG["min_avg_amount"]) & (C >= CFG["price_min"])
                & (C <= CFG["price_max"]) & ~bad_dept & (ca_recent == 0)) & static_ok
    sig = (universe & (A >= CFG["amount_mult"] * avg_amt) & (ma20 > ma20.shift(1))
           & (C > ma5) & (C > ma20) & (P["Volume"] > 0))
    if CFG["open_filter"]:
        sig &= (O < ma5) & (O < ma20)
    rng = (H - L).where(H > L)
    if CFG["close_pos_min"] is not None:
        sig &= ((C - L) / rng) >= CFG["close_pos_min"]
    if CFG["max_ext"] is not None:
        sig &= (C / ma20) <= CFG["max_ext"]
    dret = C / C.shift(1) - 1
    if CFG["gap_max"] is not None:
        sig &= O <= C.shift(1) * (1 + CFG["gap_max"])
    if CFG["day_ret_max"] is not None:
        sig &= dret <= CFG["day_ret_max"]
    if CFG["day_ret_min"] is not None:
        sig &= dret >= CFG["day_ret_min"]
    if CFG["rs_min"] is not None:
        sig &= (C / C.shift(20) - 1) >= CFG["rs_min"]
    if CFG["near_high"] is not None:
        sig &= C >= C.rolling(60, min_periods=40).max() * CFG["near_high"]
    if CFG["min_amount_today"] is not None:
        sig &= A >= CFG["min_amount_today"]
    if CFG["warn_proxy"]:
        hot = ((C / C.shift(5)) >= 1.6) | ((C / C.shift(15)) >= 2.0)
        sig &= ~hot.astype(float).rolling(10, min_periods=1).max().astype(bool)
    if CFG["ma60_filter"]:
        sig &= C > C.rolling(60, min_periods=40).mean()
    macd = C.ewm(span=CFG["macd_fast"], adjust=False).mean() - C.ewm(span=CFG["macd_slow"], adjust=False).mean()
    macd_sig = macd.ewm(span=CFG["macd_signal"], adjust=False).mean()
    if CFG["macd_entry"]:
        sig &= macd > macd_sig
    sig_cross = sig
    spike = universe & (A >= CFG["amount_mult"] * avg_amt) & (A >= (CFG["min_amount_today"] or 0))
    recent_spike = spike.shift(1).rolling(CFG["pb_lookback"], min_periods=1).max().fillna(0).astype(bool)
    cpos = (C - L) / rng
    sig_pb = (universe & recent_spike & (ma20 > ma20.shift(1)) & (L <= ma5 * 1.01) & (C > O) & (C > ma5)
              & (C > ma20) & (cpos >= 0.5) & (C / ma20 <= (CFG["max_ext"] or 9)) & (P["Volume"] > 0))
    hh20 = H.shift(1).rolling(20).max()
    sig_hb = (universe & (C > hh20) & (O < hh20) & (A >= CFG["amount_mult"] * avg_amt)
              & (A >= (CFG["min_amount_today"] or 0)) & (ma20 > ma20.shift(1)) & (cpos >= (CFG["close_pos_min"] or 0))
              & (C / ma20 <= (CFG["max_ext"] or 9) + 0.05) & (P["Volume"] > 0))
    # 과매도 반등 (역추세, 원칙 P1 완화 실험용): RSI14가 30 아래에서 30 위로 + 양봉
    dlt = C.diff(); up = dlt.clip(lower=0).rolling(14).mean(); dn = (-dlt.clip(upper=0)).rolling(14).mean()
    rsi = 100 - 100 / (1 + up / dn)
    sig_os = universe & (rsi.shift(1) < 30) & (rsi >= 30) & (C > O) & (P["Volume"] > 0)
    bb_low = ma20 - 2 * C.rolling(20).std()
    sig_bb = universe & (L <= bb_low) & (C > bb_low) & (C > O) & (cpos >= 0.6) & (P["Volume"] > 0)
    parts = {"cross": sig_cross, "pullback": sig_pb, "highbreak": sig_hb, "oversold": sig_os, "bbrebound": sig_bb}
    sig = parts[CFG["entry_types"][0]].copy()
    for k in CFG["entry_types"][1:]:
        sig |= parts[k]
    if CFG["rank_by"] == "rs20":
        strength = (C / C.shift(20)).where(sig)
    elif CFG["rank_by"] == "low_ext":
        strength = (-(C / ma20)).where(sig)
    elif CFG["rank_by"] == "rs60":
        strength = (C / C.shift(60)).where(sig)
    else:
        strength = (A / avg_amt).where(sig)
    atr_pct = ((H - L) / C).rolling(20).mean()
    maX = C.rolling(CFG["exit_ma"]).mean()
    return dict(A=A, avg_amt=avg_amt, macd_below=(macd < macd_sig), atr_pct=atr_pct, maX=maX, C=C, O=O, H=H, L=L, ma5=ma5, ma20=ma20, sig=sig, strength=strength, market=market,
                names=names, CA=P["CorpAction"], dates=C.loc[start:end].index)


def run(panel, ks, kq, start, end):
    d = prepare(panel, start, end)
    C, O, H, L, ma5, ma20 = d["C"], d["O"], d["H"], d["L"], d["ma5"], d["ma20"]
    if CFG["vp_window"]:
        d["Hv"], d["Lv"], d["Cv"], d["Av"] = H.values, L.values, C.values, d["A"].reindex_like(C).values
        d["pos_of"] = {k: i for i, k in enumerate(C.index)}; d["col_of"] = {k: j for j, k in enumerate(C.columns)}
    def _weak(x):
        m = x.rolling(CFG["idx_ma"]).mean(); w = x < m
        if CFG["idx_rising"]:
            w = w | (m <= m.shift(1))
        return w
    idx_weak = {"KOSPI": _weak(ks), "KOSDAQ": _weak(kq)}
    eq_hist = []
    cash = CFG["capital"]; pos = {}; trades = []; equity_curve = []
    peak = cash; halted = False; month_start_eq = cash; cur_month = None; prev_eq = cash
    pending = []  # nextday 모드: 전날 신호 (code, 신호일 고가)

    def sell(code, qty, price, date, reason):
        nonlocal cash
        p = pos[code]
        px = price * (1 - CFG["slip"])
        tax = tax_rate(date)
        cash += qty * px * (1 - CFG["fee"] - tax)
        pnl = qty * (px * (1 - CFG["fee"] - tax) - p["avg_cost"])
        trades.append(dict(date=date.date(), code=code, name=d["names"][code], side="SELL", qty=qty,
                           price=round(px), reason=reason, pnl=round(pnl)))
        p["qty"] -= qty; p["realized"] += pnl
        if p["qty"] == 0:
            p["closed"] = date
            trades[-1]["trade_pnl"] = round(p["realized"])
            del pos[code]

    def buy(code, qty, price, date, reason):
        nonlocal cash
        px = price * (1 + CFG["slip"])
        cost = qty * px * (1 + CFG["fee"])
        if qty <= 0 or cost > cash:
            qty = int(cash / (px * (1 + CFG["fee"])))
            cost = qty * px * (1 + CFG["fee"])
        if qty <= 0:
            return 0
        cash -= cost
        p = pos[code]
        p["avg_cost"] = (p["avg_cost"] * p["qty"] + cost) / (p["qty"] + qty)
        p["qty"] += qty
        trades.append(dict(date=date.date(), code=code, name=d["names"][code], side="BUY", qty=qty,
                           price=round(px), reason=reason, pnl=0))
        return qty

    for t, date in enumerate(d["dates"]):
        mkey = (date.year, date.month)
        if mkey != cur_month:
            cur_month = mkey; month_start_eq = prev_eq
        # ---- 보유 종목 관리 (장중 → 종가 순서) ----
        for code in list(pos):
            p = pos[code]
            o, h, l, c = O.at[date, code], H.at[date, code], L.at[date, code], C.at[date, code]
            if np.isnan(c) or d["CA"].at[date, code] == 1:
                sell(code, p["qty"], p["last_close"], date, "권리변동/거래정지 → 전일가 정리"); continue
            if p["entry_date"] == date:
                continue
            # 갭하락으로 손절가 아래 시작 → 시가 전량 정리 (신호 실패 대응)
            if o <= p["stop"]:
                sell(code, p["qty"], o, date, "갭하락 손절(시가)"); continue
            if l <= p["stop"]:
                sell(code, p["qty"], p["stop"], date, "손절"); continue
            # 불타기: 진입 다음 날 전일 고가 돌파 시 나머지 50%
            if p["days"] == 0 and p["add_qty"] > 0 and h > p["entry_high"]:
                fill = max(o, p["entry_high"])
                got = buy(code, p["add_qty"], fill, date, "추가매수(전일 고가 돌파)")
                if got:
                    risk_cap = CFG["risk_per_trade"] * p["eq_at_entry"]
                    p["stop"] = max(p["stop"], p["avg_cost"] - risk_cap / p["qty"])
                p["add_qty"] = 0
            elif p["days"] == 0:
                p["add_qty"] = 0  # 전일 고가 못 넘으면 50%만 유지
            # 1차 익절
            if not p["took1"] and h >= p["avg_cost"] * (1 + p["take1"]) and p["qty"] > 1:
                q = max(1, int(p["qty"] * CFG["partial_frac"]))
                sell(code, q, max(o, p["avg_cost"] * (1 + p["take1"])), date, f"1차 익절 +{p['take1']*100:.1f}%")
                p["took1"] = True
                if CFG["be_after_take1"]:
                    p["stop"] = max(p["stop"], p["avg_cost"])
            # 종가 판단
            if code not in pos:
                continue
            if c < ma20.at[date, code]:
                sell(code, p["qty"], c, date, "20일선 이탈 전량"); continue
            below5 = c < ma5.at[date, code]
            if CFG["partial_on_ma5"] and below5 and not p["took1"] and p["qty"] > 1:
                sell(code, max(1, int(p["qty"] * CFG["partial_frac"])), c, date, "5일선 이탈 일부"); p["took1"] = True
            belowX = c < d["maX"].at[date, code]
            p["below5_streak"] = p["below5_streak"] + 1 if belowX else 0
            if code in pos and p["below5_streak"] >= CFG["exit_streak"]:
                sell(code, p["qty"], c, date, f"{CFG['exit_ma']}일선 아래 {CFG['exit_streak']}일 전량"); continue
            if CFG["vp_window"] and not p.get("vp_done") and p["qty"] > 0:
                i = d["pos_of"][date]; w = CFG["vp_window"]
                if i >= w:
                    j = d["col_of"][code]
                    hh = d["Hv"][i - w:i, j]; ll = d["Lv"][i - w:i, j]; cc = d["Cv"][i - w:i, j]; aa = d["Av"][i - w:i, j]
                    ok = ~(np.isnan(hh) | np.isnan(ll) | np.isnan(cc) | np.isnan(aa))
                    if ok.sum() >= w * 0.8:
                        lo, hi = np.nanmin(ll[ok]), np.nanmax(hh[ok])
                        if hi > lo:
                            edges = np.linspace(lo, hi, CFG["vp_bins"] + 1)
                            tp = (hh[ok] + ll[ok] + cc[ok]) / 3
                            b = np.clip(np.searchsorted(edges, tp, side="right") - 1, 0, CFG["vp_bins"] - 1)
                            share = np.bincount(b, weights=aa[ok], minlength=CFG["vp_bins"]); share = share / share.sum()
                            heavy = [int(np.argmax(share))] if CFG["vp_heavy"] == "max" else list(np.where(share >= CFG["vp_heavy"])[0])
                            pc = p["last_close"]
                            crossed = any(pc <= edges[k + 1] < c for k in heavy)
                            amt_ok = d["A"].at[date, code] >= CFG["vp_vol"] * d["avg_amt"].at[date, code]
                            if crossed and amt_ok:
                                tq = p["tgt_qty"]
                                add = {"half": round(tq * 0.5), "full": tq, "within": max(0, tq - p["qty"])}[CFG["vp_add"]]
                                if add > 0 and buy(code, add, c, date, "매물대 돌파 불타기"):
                                    risk_cap = CFG["risk_per_trade"] * p["eq_at_entry"]
                                    p["stop"] = max(p["stop"], p["avg_cost"] - risk_cap / p["qty"])
                                    p["vp_done"] = True
            if CFG["macd_exit"] and d["macd_below"].at[date, code]:
                sell(code, p["qty"], c, date, "MACD 데드크로스 전량"); continue
            p["max_close"] = max(p.get("max_close", c), c)
            if CFG["trail_pct"] is not None and p["took1"] and c <= p["max_close"] * (1 - CFG["trail_pct"]):
                sell(code, p["qty"], c, date, "추적 손절"); continue
            p["days"] += 1; p["last_close"] = c

        # ---- 평가 & 계좌 한도 ----
        eq = cash + sum(p["qty"] * C.at[date, k] for k, p in pos.items())
        peak = max(peak, eq)
        day_ret = eq / prev_eq - 1
        if eq / peak - 1 <= CFG["mdd_stop"]:
            halted = True
        block_new = halted or day_ret <= CFG["daily_stop"] or (eq / month_start_eq - 1) <= CFG["monthly_stop"]

        # ---- 신규 진입 ----
        if CFG["entry_mode"] == "nextday":
            todays = []
            for code, sh in pending:
                h, o = H.at[date, code], O.at[date, code]
                if not np.isnan(h) and h > sh:
                    todays.append((code, max(o, sh)))
            pending = [(c_, H.at[date, c_]) for c_ in d["strength"].loc[date].dropna().sort_values(ascending=False).index[:10]]
        else:
            todays = [(c_, C.at[date, c_]) for c_ in d["strength"].loc[date].dropna().sort_values(ascending=False).index]
        if not block_new and len(pos) < CFG["max_positions"]:
            for code, entry_px in todays:
                if len(pos) >= CFG["max_positions"]:
                    break
                if code in pos:
                    continue
                c = entry_px
                stop = min(max(ma20.at[date, code] * 0.99, c * (1 - CFG["stop_max"])), c * (1 - CFG["stop_min"]))
                risk_per_share = c - stop
                target_val = CFG["max_weight"] * eq if CFG["ignore_risk_cap"] else min(CFG["risk_per_trade"] * eq / risk_per_share * c, CFG["max_weight"] * eq)
                if CFG["eq_ma"] and len(eq_hist) >= CFG["eq_ma"] and eq < np.mean(eq_hist[-CFG["eq_ma"]:]):
                    target_val *= CFG["eq_scale"]
                if idx_weak[d["market"][code] if d["market"][code] in idx_weak else "KOSPI"].get(date, False):
                    target_val *= CFG["index_weak_scale"]
                total_qty = int(target_val / c)
                strong = not idx_weak["KOSPI"].get(date, True)
                ff = CFG["strong_first_frac"] if (strong and CFG["strong_first_frac"] is not None) else CFG["first_frac"]
                first = max(1, round(total_qty * ff)) if total_qty >= 2 else total_qty
                t1 = CFG["take1"]
                if CFG["take1_atr"] is not None and not np.isnan(d["atr_pct"].at[date, code]):
                    t1 = max(t1, CFG["take1_atr"] * d["atr_pct"].at[date, code])
                if strong and CFG["strong_take1"] is not None:
                    t1 = max(t1, CFG["strong_take1"])
                if first < 1:
                    continue
                pos[code] = dict(qty=0, avg_cost=0.0, stop=stop, entry_date=date, entry_high=H.at[date, code],
                                 add_qty=total_qty - first, took1=False, below5_streak=0, days=0,
                                 eq_at_entry=eq, realized=0.0, last_close=c, take1=t1, tgt_qty=total_qty)
                got = buy(code, first, c, date, "신호 매수 50%")
                if not got:
                    del pos[code]
        eq = cash + sum(p["qty"] * C.at[date, k] for k, p in pos.items())
        equity_curve.append((date, eq)); prev_eq = eq; eq_hist.append(eq)

    # 기간 종료: 보유분은 마지막 종가로 평가 (매도 비용 반영)
    last = d["dates"][-1]
    for code in list(pos):
        sell(code, pos[code]["qty"], C.at[last, code], last, "기간 종료 평가")
    ec = pd.Series(dict(equity_curve))
    ec.iloc[-1] = cash
    tr = pd.DataFrame(trades)
    return ec, tr


def summarize(ec, tr, capital):
    closed = tr.dropna(subset=["trade_pnl"]) if "trade_pnl" in tr else pd.DataFrame({"trade_pnl": []})
    wins = closed[closed.trade_pnl > 0]; losses = closed[closed.trade_pnl <= 0]
    mdd = (ec / ec.cummax() - 1).min()
    return {
        "시작금": capital, "최종금": round(ec.iloc[-1]), "수익률": f"{(ec.iloc[-1]/capital-1)*100:+.1f}%",
        "배수": round(ec.iloc[-1] / capital, 3), "합격(2배)": bool(ec.iloc[-1] >= 2 * capital),
        "MDD": f"{mdd*100:.1f}%", "완료 거래 수": len(closed),
        "승률": f"{len(wins)/len(closed)*100:.0f}%" if len(closed) else "-",
        "평균 이익": round(wins.trade_pnl.mean()) if len(wins) else 0,
        "평균 손실": round(losses.trade_pnl.mean()) if len(losses) else 0,
        "손익비": round(wins.trade_pnl.mean() / -losses.trade_pnl.mean(), 2) if len(wins) and len(losses) and losses.trade_pnl.mean() < 0 else None,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("panel"); ap.add_argument("ks"); ap.add_argument("kq")
    ap.add_argument("start"); ap.add_argument("end")
    ap.add_argument("--no-open-filter", action="store_true")
    ap.add_argument("--capital", type=float, default=1_000_000)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    CFG["open_filter"] = not a.no_open_filter; CFG["capital"] = a.capital
    panel = pd.read_pickle(a.panel)
    ks = pd.read_csv(a.ks, index_col=0, parse_dates=True).iloc[:, 0]
    kq = pd.read_csv(a.kq, index_col=0, parse_dates=True).iloc[:, 0]
    ec, tr = run(panel, ks, kq, a.start, a.end)
    s = summarize(ec, tr, CFG["capital"])
    for k, v in s.items():
        print(f"{k}: {v}")
    if a.out:
        tr.to_csv(a.out + "_trades.csv", index=False, encoding="utf-8-sig")
        ec.to_csv(a.out + "_equity.csv", header=["equity"], encoding="utf-8-sig")
