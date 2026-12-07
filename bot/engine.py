"""하루 매매 흐름. 시간표는 bot/main.py 가 부른다.

  08:00  premarket   유니버스·일봉 준비, 계좌 대조, 월 시작 처리
  09:00  open_check  갭하락 손절 (신호 실패 대응 D-020)
  장중   monitor     30초마다 보유 종목: 손절 → 불타기 → 1차 익절
  14:55  scan        유니버스 전체 현재가 조회 → 신호 후보 추리기
  15:12  close       보유 종목 마감 판단(20일선·5일선) + 한도 점검 + 신규 매수(15:15 무렵 체결)
  15:40  report      평가금·한도 갱신, 텔레그램 일일 보고
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Callable

from . import strategy as st
from .kis import KisError
from .notifier import Notifier
from .state import StateStore

log = logging.getLogger(__name__)

INDEX_CODE = {"KOSPI": "0001", "KOSDAQ": "1001"}


class Engine:
    def __init__(self, broker, store: StateStore, notifier: Notifier, universe_fn: Callable,
                 dry_run: bool = False, params: dict = st.PARAMS, clock: Callable[[], datetime] = datetime.now):
        self.b = broker
        self.store = store
        self.n = notifier
        self.universe_fn = universe_fn
        self.dry_run = dry_run
        self.p = params
        self.now = clock
        self.s = store.load()
        self.hist: dict[str, st.DailyHistory] = {}
        self.last_px: dict[str, float] = {}

    # ---------- 공통 ----------
    def today(self) -> str:
        return self.now().strftime("%Y-%m-%d")

    def save(self):
        self.store.save(self.s)

    def mark_done(self, phase: str):
        self.s["done"][phase] = self.today()
        self.save()

    def is_done(self, phase: str) -> bool:
        return self.s["done"].get(phase) == self.today()

    def new_entries_allowed(self) -> tuple[bool, str]:
        if self.s["halted"]:
            return False, f"봇 정지 상태 ({self.s['halt_reason']})"
        if self.s["blocked_date"] == self.today():
            return False, self.s["blocked_reason"]
        return True, ""

    def block_today(self, reason: str):
        if self.s["blocked_date"] != self.today():
            self.s["blocked_date"], self.s["blocked_reason"] = self.today(), reason
            self.save()
            self.n.send(f"⛔ 오늘 신규 매수 중단: {reason}")

    def equity(self) -> float:
        return self.s["cash"] + sum(p["qty"] * self.last_px.get(c, p["last_price"])
                                    for c, p in self.s["positions"].items())

    def history(self, code: str) -> st.DailyHistory:
        if code not in self.hist:
            _, h = self.b.daily_history(code, self.now())
            self.hist[code] = h
        return self.hist[code]

    # ---------- 주문 ----------
    def execute(self, side: str, code: str, qty: int, ref_price: float, reason: str) -> int:
        """시장가 주문 후 장부 반영. 실제 체결 수량을 돌려준다."""
        pos = self.s["positions"].get(code)
        name = pos["name"] if pos else code
        if qty <= 0:
            return 0
        if side == "buy" and not self.dry_run:
            cash_ok = self.b.buyable_cash(code)
            if cash_ok < qty * ref_price * 1.02:   # 미수 금지 (D-005)
                qty = int(cash_ok / (ref_price * 1.02))
                if qty <= 0:
                    self.n.send(f"⚠️ {name} 매수 건너뜀: 주문가능금액 부족")
                    return 0
        order_no, filled, px = "", qty, ref_price
        if not self.dry_run:
            order_no = self.b.order_market(side, code, qty)
            filled, px = 0, 0.0
            for _ in range(5):
                time.sleep(1.5)
                filled, px = self.b.fill_of(order_no, code, self.now())
                if filled >= qty:
                    break
            if filled == 0:
                # 체결 확인이 늦을 때: 주문 수량·현재가로 기록하고 장 마감 후 잔고와 대조한다.
                filled, px = qty, ref_price
                self.n.send(f"⚠️ {name} {side} 체결 확인 지연 (주문 {order_no}). 마감 후 잔고로 대조합니다.")
        pnl = None
        if side == "buy":
            cost = filled * px * (1 + self.p["fee"])
            self.s["cash"] -= cost
            pos["avg_cost"] = (pos["avg_cost"] * pos["qty"] + cost) / (pos["qty"] + filled)
            pos["qty"] += filled
        else:
            proceeds = filled * px * (1 - self.p["fee"] - self.p["tax"])
            self.s["cash"] += proceeds
            pnl = proceeds - filled * pos["avg_cost"]
            pos["realized"] = pos.get("realized", 0.0) + pnl
            pos["qty"] -= filled
        self.store.append_trade(dict(time=self.now().isoformat(timespec="seconds"), code=code, name=name,
                                     side=side.upper(), qty=filled, price=round(px), reason=reason,
                                     pnl="" if pnl is None else round(pnl), order_no=order_no,
                                     dry_run=int(self.dry_run)))
        icon = "🟢 매수" if side == "buy" else "🔴 매도"
        extra = f" 손익 {pnl:+,.0f}원" if pnl is not None else ""
        self.n.send(f"{icon} {name}({code}) {filled}주 @ {px:,.0f} — {reason}{extra}")
        if pos["qty"] <= 0:
            self.n.send(f"✅ {name} 거래 종료, 누적 손익 {pos['realized']:+,.0f}원")
            del self.s["positions"][code]
        self.save()
        return filled

    # ---------- 단계 ----------
    def premarket(self):
        now = self.now()
        month = now.strftime("%Y-%m")
        if self.s["month"] != month:
            self.s["month"] = month
            self.s["month_start_equity"] = self.s["prev_close_equity"]
        try:
            self.s["universe"] = self.universe_fn(now.date())
            self.s["universe_date"] = self.today()
        except Exception as e:  # 유니버스 실패 시 어제 것을 쓰되 알림
            log.exception("유니버스 갱신 실패")
            self.n.send(f"⚠️ 유니버스 갱신 실패, 이전 목록 사용 ({len(self.s['universe'])}종목): {e}")
        self.reconcile()
        # 일봉을 미리 받아 둔다 (장 마감 전 스캔 시간을 줄이기 위해)
        for u in self.s["universe"]:
            try:
                self.history(u["code"])
            except KisError as e:
                log.warning("일봉 실패 %s: %s", u["code"], e)
        for code in self.s["positions"]:
            try:
                self.history(code)
            except KisError as e:
                log.warning("일봉 실패 %s: %s", code, e)
        self.mark_done("premarket")
        msg = (f"🌅 장 시작 준비: 유니버스 {len(self.s['universe'])}종목, 보유 {len(self.s['positions'])}종목, "
               f"장부 평가 {self.equity():,.0f}원")
        if self.s["halted"]:
            msg += f"\n⛔ 봇 정지 상태: {self.s['halt_reason']} (신규 매수 없음, 보유 종목 손절·청산만 진행)"
        self.n.send(msg)

    def reconcile(self):
        """봇 장부와 실제 계좌 잔고 대조. 차이가 있으면 알리고 계좌 수량에 맞춘다."""
        if self.dry_run:
            return
        try:
            holdings, _ = self.b.balance()
        except KisError as e:
            self.block_today(f"잔고 조회 오류: {e}")
            return
        for code, pos in list(self.s["positions"].items()):
            real = holdings.get(code, {}).get("qty", 0)
            if real != pos["qty"]:
                self.n.send(f"⚠️ 수량 불일치 {pos['name']}({code}): 장부 {pos['qty']} / 계좌 {real}. 계좌 기준으로 맞춤")
                if real == 0:
                    del self.s["positions"][code]
                else:
                    pos["qty"] = real
        self.save()

    def _pos_actions(self, is_open_check: bool):
        for code in list(self.s["positions"]):
            pos = self.s["positions"].get(code)
            if not pos or pos["entry_date"] == self.today():
                continue   # 진입 당일은 판단하지 않음 (백테스트와 동일)
            try:
                q = self.b.quote(code)
            except KisError as e:
                log.warning("시세 실패 %s: %s", code, e)
                continue
            if q.price <= 0:
                continue
            self.last_px[code] = q.price
            if q.vi or not q.tradable:
                continue   # VI·거래정지: 주문 보류, 해제 후 판단 (D-020)
            for a in st.intraday_actions(pos, q.price, is_open_check, self.p):
                pos = self.s["positions"].get(code)
                if not pos:
                    break
                if a.kind == "sell":
                    got = self.safe_execute("sell", code, min(a.qty, pos["qty"]), q.price, a.reason)
                    if got and a.reason.startswith("1차 익절"):
                        pos["took1"] = True
                        if code in self.s["positions"]:
                            old_stop = pos["stop"]
                            pos["stop"] = st.stop_after_take1(pos["stop"], pos["avg_cost"], self.p)
                            if pos["stop"] != old_stop:
                                log.info("본전 손절로 올림 %s: %s → %s", code, f"{old_stop:,.0f}", f"{pos['stop']:,.0f}")
                elif a.kind == "buy":
                    allowed, why = self.new_entries_allowed()
                    pos["add_qty"] = 0   # 성공·실패와 관계없이 불타기는 한 번만
                    if allowed:
                        got = self.safe_execute("buy", code, a.qty, q.price, a.reason)
                        if got and code in self.s["positions"]:
                            pos["stop"] = st.stop_after_add(pos["stop"], pos["avg_cost"], pos["qty"],
                                                            pos["eq_at_entry"], self.p)
                    else:
                        log.info("불타기 생략 (%s): %s", why, code)
                    self.save()

    def safe_execute(self, side, code, qty, px, reason) -> int:
        try:
            return self.execute(side, code, qty, px, reason)
        except KisError as e:
            self.n.send(f"❗ 주문 오류 {code} {side} {qty}주 ({reason}): {e}")
            self.block_today(f"주문 오류: {e}")
            return 0

    def open_check(self):
        self._pos_actions(is_open_check=True)
        self.mark_done("open")

    def monitor(self):
        self._pos_actions(is_open_check=False)

    def scan(self):
        """유니버스 전체 현재가로 신호 후보를 추린다 (최종 판단은 close 에서 다시 조회)."""
        allowed, why = self.new_entries_allowed()
        cands = []
        last_mon = time.monotonic()
        if allowed:
            for u in self.s["universe"]:
                if time.monotonic() - last_mon > 60:   # 스캔 중에도 1분마다 보유 종목 손절 점검
                    self.monitor()
                    last_mon = time.monotonic()
                code = u["code"]
                if code in self.s["positions"]:
                    continue
                try:
                    q = self.b.quote(code)
                    sig = st.check_signal(q, self.history(code), self.p)
                except KisError as e:
                    log.warning("스캔 실패 %s: %s", code, e)
                    continue
                if sig:
                    cands.append(dict(code=code, market=u.get("market", "KOSPI"), strength=sig.strength))
            cands.sort(key=lambda c: -c["strength"])
        self.s["candidates"] = cands[:15]
        self.mark_done("scan")
        log.info("후보 %d개 (%s)", len(cands), why or "정상")

    def close(self):
        today = self.today()
        # 1) 보유 종목 마감 판단
        for code in list(self.s["positions"]):
            pos = self.s["positions"][code]
            if pos["entry_date"] == today:
                continue
            try:
                q = self.b.quote(code)
                h = self.history(code)
            except KisError as e:
                self.n.send(f"⚠️ {pos['name']} 마감 판단 시세 오류: {e}")
                continue
            self.last_px[code] = q.price
            if pos["days"] == 0:
                pos["add_qty"] = 0   # 다음 날 전일 고가를 못 넘으면 50%만 유지 (D-020)
            if q.vi or not q.tradable:
                continue
            acts, streak = st.close_actions(pos, q.price, h.closes, self.p["exit_streak"])
            pos["below5_streak"] = streak
            for a in acts:
                pos = self.s["positions"].get(code)
                if not pos:
                    break
                got = self.safe_execute("sell", code, min(a.qty, pos["qty"]), q.price, a.reason)
                if got and a.reason.startswith("5일선 이탈") and code in self.s["positions"]:
                    pos["took1"] = True
            if code in self.s["positions"]:
                pos["days"] += 1
                pos["last_price"] = q.price
        self.save()

        # 2) 계좌 한도 점검 (01 문서)
        eq = self.equity()
        self.s["peak"] = max(self.s["peak"], eq)
        block, halt, reason = st.risk_block(eq, self.s["prev_close_equity"], self.s["month_start_equity"],
                                            self.s["peak"], self.p)
        if halt and not self.s["halted"]:
            self.s["halted"], self.s["halt_reason"] = True, reason
            self.save()
            self.n.send(f"🛑 봇 정지: {reason}. 신규 매수를 멈춥니다. 점검 후 `python -m bot resume` 으로 재개하세요.")
        elif block:
            self.block_today(reason)

        # 3) 신규 매수 (15:15 무렵)
        allowed, why = self.new_entries_allowed()
        if allowed and len(self.s["positions"]) < self.p["max_positions"]:
            self._enter(eq)
        elif not allowed:
            log.info("신규 매수 없음: %s", why)
        self.mark_done("close")

    def _index_weak(self, market: str, cache: dict) -> bool:
        idx = INDEX_CODE.get(market, "0001")
        if idx not in cache:
            closes = self.b.index_closes(idx, self.now())
            # 지수 자료가 부족하면 약세로 본다 (강세 100% 진입을 하지 않는 쪽이 보수적)
            cache[idx] = len(closes) < 20 or closes[-1] < sum(closes[-20:]) / 20
        return cache[idx]

    def _enter(self, eq: float):
        idx_cache: dict = {}
        for c in self.s["candidates"]:
            if len(self.s["positions"]) >= self.p["max_positions"]:
                break
            code = c["code"]
            if code in self.s["positions"]:
                continue
            try:
                q = self.b.quote(code)   # 최신 값으로 다시 확인
                sig = st.check_signal(q, self.history(code), self.p)
                if not sig:
                    continue
                weak = self._index_weak(c.get("market", "KOSPI"), idx_cache)
                kospi_strong = not self._index_weak("KOSPI", idx_cache)
            except KisError as e:
                self.block_today(f"매수 전 조회 오류: {e}")
                return
            if weak and self.p["index_weak_scale"] <= 0:
                log.info("진입 안 함 %s: 지수 20일선 아래 (D-040)", code)
                continue
            stop = st.initial_stop(sig.price, sig.ma20, self.p)
            why = st.entry_block_reason(q, stop, self.p)
            if why:
                log.info("진입 차단 %s: %s", code, why)
                continue
            first, add = st.position_size(sig.price, stop, eq, weak, self.p, kospi_strong=kospi_strong)
            if first * sig.price * (1 + self.p["fee"]) > self.s["cash"]:
                first = int(self.s["cash"] / (sig.price * (1 + self.p["fee"])))
            if first < 1:
                continue
            self.s["positions"][code] = dict(
                name=q.name, qty=0, avg_cost=0.0, stop=stop, entry_date=self.today(), entry_high=q.high,
                add_qty=add, took1=False, below5_streak=0, days=0, eq_at_entry=eq, realized=0.0,
                last_price=sig.price, index_weak=weak)
            label = "신호 매수 100% (코스피 강세)" if add == 0 and kospi_strong else "신호 매수 50%"
            got = self.safe_execute("buy", code, first, sig.price, label)
            if not got and code in self.s["positions"] and self.s["positions"][code]["qty"] == 0:
                del self.s["positions"][code]
                self.save()
            elif got:
                plan = f"추가매수 대기 {add}주 (내일 {q.high:,.0f} 돌파 시)" if add else "추가매수 없음"
                self.n.send(f"   손절가 {stop:,.0f} / {plan}")

    def report(self):
        if not self.dry_run:
            self.reconcile()
            for code in self.s["positions"]:
                try:
                    self.last_px[code] = self.b.quote(code).price
                except KisError:
                    pass
        eq = self.equity()
        prev = self.s["prev_close_equity"]
        self.s["peak"] = max(self.s["peak"], eq)
        lines = [f"📊 {self.today()} 마감 보고 ({'모의 주문 없이 점검' if self.dry_run else '모의투자'})",
                 f"장부 평가금 {eq:,.0f}원 (전일 대비 {eq / prev - 1:+.2%}, 이달 {eq / self.s['month_start_equity'] - 1:+.2%}, "
                 f"최고점 대비 {eq / self.s['peak'] - 1:+.2%})",
                 f"현금 {self.s['cash']:,.0f}원"]
        for code, p in self.s["positions"].items():
            px = self.last_px.get(code, p["last_price"])
            lines.append(f"· {p['name']} {p['qty']}주 평단 {p['avg_cost']:,.0f} 현재 {px:,.0f} "
                         f"({px / p['avg_cost'] - 1:+.1%}) 손절 {p['stop']:,.0f}")
        if self.s["halted"]:
            lines.append(f"⛔ 정지 중: {self.s['halt_reason']}")
        self.s["prev_close_equity"] = eq
        self.mark_done("report")
        self.n.send("\n".join(lines))
