"""실행 진입점.

  python -m bot check            설정·토큰·잔고·시세 조회만 점검 (주문 없음)
  python -m bot run              장 시간표대로 계속 실행 (서버에서 systemd 로 띄움)
  python -m bot once <단계>       한 단계만 실행: premarket | open | monitor | scan | close | report
  python -m bot status           장부 상태 보기
  python -m bot resume           MDD·월 한도로 멈춘 봇을 다시 켜기 (사용자가 점검 후 직접)
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, time as dtime
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

from .config import ConfigError, load_config
from .engine import Engine
from .kis import KisClient, KisError
from .notifier import Notifier
from .state import StateStore
from .universe import build_universe

KST = ZoneInfo("Asia/Seoul")
log = logging.getLogger("bot")

SCHEDULE = [  # (단계, 시작 시각) — 하루 한 번
    ("premarket", dtime(8, 0)),
    ("open", dtime(9, 0, 30)),
    ("scan", dtime(14, 50)),
    ("close", dtime(15, 12)),
    ("report", dtime(15, 40)),
]
MONITOR_FROM, MONITOR_TO, MONITOR_EVERY = dtime(9, 1), dtime(15, 10), 30


def now_kst() -> datetime:
    return datetime.now(KST).replace(tzinfo=None)


def is_trading_day(d) -> bool:
    if d.weekday() >= 5:
        return False
    try:
        import exchange_calendars as xc
        cal = xc.get_calendar("XKRX")
        if cal.first_session.date() <= d <= cal.last_session.date():
            return bool(cal.is_session(d.isoformat()))
        log.warning("휴장일 달력 범위를 벗어남 — 평일로 간주. exchange_calendars 를 업데이트하세요.")
    except ImportError:
        log.warning("exchange_calendars 없음 — 평일로 간주")
    return True


def setup_logging(data_dir):
    # Windows 콘솔(cp949)에서 이모지 알림 로그가 깨지지 않게 UTF-8 로 출력
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    data_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    fh = RotatingFileHandler(data_dir / "bot.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    root.handlers = [sh, fh]


def build(env_file: str):
    cfg = load_config(env_file)
    setup_logging(cfg.data_dir)
    mode = "모의투자" if cfg.is_paper else "⚠️실전"
    notifier = Notifier(cfg.telegram_token, cfg.telegram_chat_id, prefix=f"[{mode}] ")
    broker = KisClient(cfg)
    store = StateStore(cfg.data_dir, cfg.capital)
    engine = Engine(broker, store, notifier,
                    universe_fn=lambda d: build_universe(d, cfg.data_dir / "snapshots"),
                    dry_run=cfg.dry_run, clock=now_kst)
    return cfg, broker, engine


def run_phase(engine: Engine, phase: str):
    fn = {"premarket": engine.premarket, "open": engine.open_check, "monitor": engine.monitor,
          "scan": engine.scan, "close": engine.close, "report": engine.report}[phase]
    try:
        fn()
    except KisError as e:
        log.exception("단계 %s API 오류", phase)
        engine.block_today(f"{phase} 단계 API 오류: {e}")   # 오류 시 신규 매수 중단 후 알림 (D-020)
    except Exception as e:
        log.exception("단계 %s 오류", phase)
        engine.n.send(f"❗ {phase} 단계 오류: {e!r}")
        engine.block_today(f"{phase} 단계 오류")


def loop(engine: Engine):
    engine.n.send("🤖 봇 시작" + (" (주문 없이 점검 모드)" if engine.dry_run else ""))
    last_mon = 0.0
    while True:
        now = now_kst()
        if not is_trading_day(now.date()):
            time.sleep(600)
            continue
        t = now.time()
        for phase, start in SCHEDULE:
            if t >= start and not engine.is_done(phase):
                # 늦게 켜졌을 때: 장 시작 전 단계는 따라잡고, 지난 장중 단계(open/scan/close)는 건너뛴다
                if phase in ("open",) and t > dtime(9, 30):
                    engine.mark_done(phase)
                    continue
                if phase in ("scan", "close") and t > dtime(15, 19):
                    engine.mark_done(phase)
                    continue
                if phase == "close" and not engine.is_done("scan"):
                    run_phase(engine, "scan")
                if phase in ("open", "scan", "close") and not engine.is_done("premarket"):
                    run_phase(engine, "premarket")
                log.info("단계 시작: %s", phase)
                run_phase(engine, phase)
        if MONITOR_FROM <= t <= MONITOR_TO and time.monotonic() - last_mon >= MONITOR_EVERY:
            run_phase(engine, "monitor")
            last_mon = time.monotonic()
        time.sleep(5)


def check(cfg, broker: KisClient):
    print(f"모드: {'모의투자' if cfg.is_paper else '실전'}  도메인: {cfg.base_url}  주문 없이 점검: {cfg.dry_run}")
    print(f"계좌: {cfg.cano[:2]}******-{cfg.acnt_prdt_cd}  운용금액: {cfg.capital:,.0f}원")
    broker.token()
    print("토큰 발급: OK")
    holdings, summary = broker.balance()
    print(f"잔고 조회: OK (보유 {len(holdings)}종목, 총평가 {float(summary.get('tot_evlu_amt', 0) or 0):,.0f}원)")
    q = broker.quote("005930")
    print(f"시세 조회: OK (삼성전자 현재가 {q.price:,.0f})")
    print(f"종목 상태 필드: {'정상 수신' if q.tradable else '없음 또는 차단 상태 → 이대로면 모든 매수가 막힘, 알려 주세요'}")
    print(f"텔레그램: {'설정됨' if cfg.telegram_token and cfg.telegram_chat_id else '미설정 (로그만 남김)'}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m bot")
    ap.add_argument("cmd", choices=["check", "run", "once", "status", "resume"])
    ap.add_argument("phase", nargs="?")
    ap.add_argument("--env-file", default=".env")
    a = ap.parse_args(argv)
    try:
        cfg, broker, engine = build(a.env_file)
    except ConfigError as e:
        print(f"설정 오류: {e}")
        return 2
    if a.cmd == "check":
        try:
            check(cfg, broker)
        except KisError as e:
            print(f"점검 실패: {e}")
            return 1
        if a.phase == "telegram":
            engine.n.send("텔레그램 연결 테스트")
    elif a.cmd == "run":
        loop(engine)
    elif a.cmd == "once":
        run_phase(engine, a.phase or "report")
    elif a.cmd == "status":
        s = engine.s
        print(f"장부 현금 {s['cash']:,.0f}원, 최고점 {s['peak']:,.0f}원, 정지={s['halted']} {s['halt_reason']}")
        for code, p in s["positions"].items():
            print(f"  {p['name']}({code}) {p['qty']}주 평단 {p['avg_cost']:,.0f} 손절 {p['stop']:,.0f}")
    elif a.cmd == "resume":
        engine.s["halted"], engine.s["halt_reason"] = False, ""
        engine.s["peak"] = max(engine.equity(), 1.0)   # 재개 시점을 새 기준으로
        engine.s["month_start_equity"] = engine.equity()
        engine.save()
        engine.n.send("▶️ 사용자가 봇을 재개했습니다. 최고점·월 기준을 현재 평가금으로 다시 잡았습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
