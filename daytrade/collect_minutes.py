"""단타 백테스트용 1분봉 수집기 (KIS 주식일별분봉조회, 조회만 함 · 주문 없음).

사용 (저장소 폴더에서, .env 에 KIS 키가 있어야 함):
    python -m daytrade.collect_minutes --probe            # 키로 과거 분봉 조회가 되는지 1건만 시험
    python -m daytrade.collect_minutes --days 60          # 최근 60거래일 후보 종목 수집 (이어받기 가능)
    python -m daytrade.collect_minutes --days 60 --min-amount 300   # 거래대금 300억 이상만
    python -m daytrade.collect_minutes --days 60 --codes 069500 --out data/market   # KODEX 200 (시장 흐름)
    python -m daytrade.collect_minutes --days 60 --list daytrade/top50_prev_amount.csv   # 전일 거래대금 상위 50

- 후보 목록: daytrade/candidates.csv (일봉 기준으로 그날 고가가 전일 대비 +4% 이상이거나
  저가가 시초가 대비 -3% 이하였던 종목, 거래대금 100억 이상). 최근 날짜·거래대금 큰 순.
- 저장: data/minutes/YYYYMMDD/CODE.csv (data/ 는 .gitignore). 이미 받은 파일은 건너뜀 → 중간에 꺼도 이어받기.
- KIS 서버는 분봉을 최대 1년 보관. 한 번 호출에 120개 분봉 → 하루(381개)에 약 4번 호출.
"""
from __future__ import annotations

import argparse
import csv
import sys
import os
import queue
import threading
import time
from datetime import datetime, timedelta
from datetime import time as dtime
from pathlib import Path

from bot.config import load_config
from bot.kis import KisClient, KisError

PATH = "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice"
TR_ID = "FHKST03010230"
FIELDS = ["time", "open", "high", "low", "close", "volume", "amount"]
HERE = Path(__file__).resolve().parent


class ReadOnlyKis(KisClient):
    """수집 전용: 시세 조회(GET /quotations/)만 허용. 주문·계좌 조회는 코드 단계에서 막는다 (실전 키 안전장치)."""

    def _call(self, method, path, tr_id, params, tr_cont="", retries=3):
        if method != "GET" or "/quotations/" not in path:
            raise RuntimeError(f"수집기는 시세 조회만 합니다: {method} {path}")
        return super()._call(method, path, tr_id, params, tr_cont, retries)

    def order_market(self, *a, **k):  # noqa: D401
        raise RuntimeError("수집기에서는 주문할 수 없습니다.")


def first_available(kis, dates: list[str], probe: str = "005930") -> str:
    """dates(오름차순) 중 KIS 서버에 1분봉이 남아 있는 가장 오래된 날."""
    for d in dates[:30]:
        if fetch_day(kis, probe, d):
            return d
    return dates[0]


def keep_awake() -> None:
    """수집하는 동안 윈도우가 절전 모드로 들어가지 않게 한다 (프로그램이 끝나면 자동으로 풀림)."""
    if sys.platform == "win32":
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def fetch_day(kis: KisClient, code: str, date: str) -> list[dict]:
    """한 종목·하루의 1분봉 (09:00~15:30, 오래된 순)."""
    bars: dict[str, dict] = {}
    hour = "153000"
    for _ in range(8):
        body, _ = kis._call("GET", PATH, TR_ID, {
            "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code,
            "FID_INPUT_HOUR_1": hour, "FID_INPUT_DATE_1": date,
            "FID_PW_DATA_INCU_YN": "N", "FID_FAKE_TICK_INCU_YN": ""})
        rows = [r for r in body.get("output2", []) or [] if r.get("stck_bsop_date") == date
                and r.get("stck_cntg_hour")]
        new = 0
        for r in rows:
            t = r["stck_cntg_hour"]
            if t not in bars:
                new += 1
                bars[t] = {"time": t, "open": r.get("stck_oprc"), "high": r.get("stck_hgpr"),
                           "low": r.get("stck_lwpr"), "close": r.get("stck_prpr"),
                           "volume": r.get("cntg_vol"), "amount": r.get("acml_tr_pbmn")}
        if not rows or new == 0:
            break
        earliest = min(r["stck_cntg_hour"] for r in rows)
        if earliest <= "090000":
            break
        hour = earliest
    return [bars[t] for t in sorted(bars)]


# 스윙 봇이 같은 앱키(초당 2건 한도)를 쓰므로 평일 07:30~16:00 에는 수집하지 않는다.
# (스윙 봇: 08:00 장 전 준비, 09:00~15:20 장중, 15:40 일일 보고)
PAUSE_FROM, PAUSE_TO = dtime(7, 30), dtime(16, 0)


def allowed(now: datetime) -> bool:
    return now.weekday() >= 5 or not (PAUSE_FROM <= now.time() < PAUSE_TO)


def wait_until_allowed(now_fn=datetime.now, sleep=time.sleep) -> None:
    """수집 금지 시간이면 16:00 까지 기다린다."""
    now = now_fn()
    if allowed(now):
        return
    resume = datetime.combine(now.date(), PAUSE_TO)
    print(f"  [쉬는 시간] 스윙 봇 시간대라 {resume:%m-%d %H:%M} 까지 멈춥니다.", flush=True)
    while not allowed(now_fn()):
        sleep(min(300, max(1, (resume - now_fn()).total_seconds())))
    print(f"  [다시 시작] {now_fn():%m-%d %H:%M}", flush=True)


def save(path: Path, bars: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(bars)
    tmp.replace(path)


def load_candidates(days: int, min_amount_eok: int = 0) -> list[tuple[str, str]]:
    with (HERE / "candidates.csv").open() as f:
        rows = list(csv.DictReader(f))
    dates = sorted({r["Date"] for r in rows}, reverse=True)[:days]
    keep = set(dates)
    return [(r["Date"], r["Code"]) for r in rows
            if r["Date"] in keep and int(r["amount_eok"]) >= min_amount_eok]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="1건만 받아서 조회 가능 여부 확인")
    ap.add_argument("--days", type=int, default=60, help="최근 몇 거래일 후보를 받을지")
    ap.add_argument("--limit", type=int, default=0, help="이번 실행에서 받을 최대 종목-일 수 (0=전부)")
    ap.add_argument("--min-amount", type=int, default=0, help="그날 거래대금 하한(억원). 예: 300")
    ap.add_argument("--list", default="", help="수집 목록 CSV(Date,Code) 경로. 예: daytrade/top50_prev_amount.csv (전일 거래대금 상위 50)")
    ap.add_argument("--codes", default="", help="지정 종목만 모든 날짜 수집 (예: 069500 = KODEX 200, 시장 흐름 확인용)")
    ap.add_argument("--out", default="data/minutes")
    ap.add_argument("--oldest-first", action="store_true", help="오래된 날짜부터 (서버에서 먼저 지워지는 날부터)")
    ap.add_argument("--env-file", default=".env", help="키 파일. 실전 조회용 키는 .env.collect (스윙 봇 .env 와 분리)")
    ap.add_argument("--workers", type=int, default=0, help="동시 조회 수 (0=자동: 초당 한도에 맞춤)")
    ap.add_argument("--rate", type=float, default=0, help="초당 조회 한도 (0=기본: 모의 1.8, 실전 15)")
    ap.add_argument("--paper-too", action="store_true",
                    help="모의 키(.env)도 함께 사용 (평일 07:30~16:00 에는 모의 키만 쉼)")
    ap.add_argument("--anytime", action="store_true", help="평일 07:30~16:00 에도 수집 (스윙 봇이 안 돌 때만)")
    a = ap.parse_args(argv)

    def client(env_file: str, rate: float):
        # 키 파일마다 따로 읽는다 (앞서 읽은 파일의 값이 섞이지 않게 KIS_/BOT_ 환경변수를 잠시 비움)
        saved = {n: v for n, v in os.environ.items() if n.startswith(("KIS_", "BOT_"))}
        for n in saved:
            del os.environ[n]
        try:
            cfg = load_config(env_file, require_keys=False)   # 시세 조회만 하므로 계좌번호는 필요 없음
        finally:
            for n in [n for n in os.environ if n.startswith(("KIS_", "BOT_"))]:
                del os.environ[n]
            os.environ.update(saved)
        if not (cfg.app_key and cfg.app_secret):
            raise SystemExit(f"{env_file} 에 KIS_APP_KEY / KIS_APP_SECRET 이 없습니다.")
        k = ReadOnlyKis(cfg)
        if rate:
            k._min_interval = 1.0 / rate
        return cfg, k

    cfg, kis = client(a.env_file, a.rate)
    out = Path(a.out)
    rate = a.rate or cfg.rate_per_sec
    workers = a.workers or max(2, round(rate * 2))   # 응답에 1~1.5초 걸려서 한도만큼 겹쳐 보냄
    anytime = a.anytime or not cfg.is_paper           # 실전(수집 전용) 키는 스윙 봇과 키가 달라 장중에도 받음
    lanes = [(kis, workers, anytime, f"{'모의' if cfg.is_paper else '실전'}({a.env_file})")]
    if a.paper_too:
        pcfg, pkis = client(".env", 0)
        lanes.append((pkis, 3, False, "모의(.env, 평일 07:30~16:00 쉼)"))
    for k, w, any_, name in lanes:
        print(f"[분봉 수집] {name}: 동시 {w}개, 초당 최대 {1 / k._min_interval:.1f}건 (조회만, 주문 없음)")

    if a.probe:
        date, code = load_candidates(1)[0]
        try:
            bars = fetch_day(kis, code, date)
        except KisError as e:
            print(f"실패: {e} → 이 키로는 과거 분봉 조회가 안 됩니다. 결과를 Claude에게 알려 주세요.")
            return 2
        print(f"성공: {code} {date} 분봉 {len(bars)}개 (첫 {bars[0]['time'] if bars else '-'}, "
              f"마지막 {bars[-1]['time'] if bars else '-'})")
        return 0 if len(bars) > 300 else 3

    if a.list:
        rows = []
        for rank, path in enumerate(a.list.split(",")):      # 여러 목록은 쉼표로 (겹치는 종목-일은 한 번만)
            with open(path, encoding="utf-8") as f:
                rows += [dict(r, _rank=rank) for r in csv.DictReader(f)]
        dates = sorted({r["Date"] for r in rows}, reverse=True)[:a.days]
        keep = set(dates)
        first: dict[tuple[str, str], int] = {}
        for r in rows:
            if r["Date"] in keep:
                first.setdefault((r["Date"], r["Code"]), r["_rank"])
        rank_of = first
        pairs = sorted(first)
    elif a.codes:
        dates = sorted({d for d, _ in load_candidates(a.days)}, reverse=True)
        pairs = [(d, c) for d in dates for c in a.codes.split(",")]
    else:
        pairs = load_candidates(a.days, a.min_amount)
    todo = [(d, c) for d, c in pairs if not (out / d / f"{c}.csv").exists()]
    # 서버에서 이미 지워진 날은 빼기 (빈 파일로 저장돼 '받은 것'으로 잘못 남지 않게)
    if todo:
        first = first_available(kis, sorted({d for d, _ in todo}))
        dropped = sum(1 for d, _ in todo if d < first)
        if dropped:
            print(f"서버에 남아 있는 가장 오래된 날 {first}: 그 전 {dropped}건은 이미 지워져서 건너뜀")
        todo = [(d, c) for d, c in todo if d >= first]
    if a.oldest_first:
        # 목록 순서가 우선 (앞에 적은 목록부터), 같은 목록 안에서는 오래된 날부터
        todo.sort(key=lambda dc: (rank_of.get(dc, 0) if a.list else 0, dc))
    if a.limit:
        todo = todo[:a.limit]
    print(f"받을 종목-일: {len(todo)}개 (이미 받은 것은 건너뜀)")
    t0 = time.time()
    q: queue.Queue = queue.Queue()
    for it in todo:
        q.put((it, 0))
    state = {"done": 0, "gave_up": 0}
    lock = threading.Lock()

    def worker(k, any_: bool):
        while True:
            if not any_:
                wait_until_allowed()
            try:
                (d, c), tries = q.get_nowait()
            except queue.Empty:
                return
            try:
                bars = fetch_day(k, c, d)
                save(out / d / f"{c}.csv", bars)   # 거래정지 등으로 분봉이 없으면 빈 파일 (다시 받지 않게)
            except KisError as e:
                if tries < 3:
                    q.put(((d, c), tries + 1))     # 뒤로 돌려서 나중에 다시
                    time.sleep(2)
                    continue
                print(f"  실패(포기) {c} {d}: {e}", flush=True)
                with lock:
                    state["gave_up"] += 1
            with lock:
                state["done"] += 1
                i = state["done"]
                if i % 200 == 0 or i == len(todo):
                    el = time.time() - t0
                    print(f"  {datetime.now():%m-%d %H:%M}  {i}/{len(todo)}  (지금 {d})  경과 {el/60:.0f}분, "
                          f"남은 예상 {el/i*(len(todo)-i)/60:.0f}분", flush=True)

    keep_awake()
    threads = []
    for k, w, any_, _ in lanes:
        k.token()   # 토큰을 먼저 한 번 받아 둔다 (여러 스레드가 동시에 발급 요청하지 않게)
        for _ in range(w):
            t = threading.Thread(target=worker, args=(k, any_), daemon=True)
            t.start()
            threads.append(t)
    for t in threads:
        t.join()
    if state["gave_up"]:
        print(f"{state['gave_up']}건은 받지 못했습니다. 다시 실행하면 그것만 다시 받습니다.")
        return 1
    print("완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
