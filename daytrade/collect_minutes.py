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
import time
from pathlib import Path

from bot.config import load_config
from bot.kis import KisClient, KisError

PATH = "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice"
TR_ID = "FHKST03010230"
FIELDS = ["time", "open", "high", "low", "close", "volume", "amount"]
HERE = Path(__file__).resolve().parent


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
    a = ap.parse_args(argv)

    cfg = load_config()
    kis = KisClient(cfg)
    out = Path(a.out)
    print(f"[분봉 수집] 서버: {'모의' if cfg.is_paper else '실전'} (조회만, 주문 없음)")

    if a.probe:
        date, code = load_candidates(1)[0]
        try:
            bars = fetch_day(kis, code, date)
        except KisError as e:
            print(f"실패: {e}\n→ 이 키로는 과거 분봉 조회가 안 됩니다. 결과를 Claude에게 알려 주세요.")
            return 2
        print(f"성공: {code} {date} 분봉 {len(bars)}개 (첫 {bars[0]['time'] if bars else '-'}, "
              f"마지막 {bars[-1]['time'] if bars else '-'})")
        return 0 if len(bars) > 300 else 3

    if a.list:
        with open(a.list, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        dates = sorted({r["Date"] for r in rows}, reverse=True)[:a.days]
        keep = set(dates)
        pairs = [(r["Date"], r["Code"]) for r in rows if r["Date"] in keep]
    elif a.codes:
        dates = sorted({d for d, _ in load_candidates(a.days)}, reverse=True)
        pairs = [(d, c) for d in dates for c in a.codes.split(",")]
    else:
        pairs = load_candidates(a.days, a.min_amount)
    todo = [(d, c) for d, c in pairs if not (out / d / f"{c}.csv").exists()]
    if a.limit:
        todo = todo[:a.limit]
    print(f"받을 종목-일: {len(todo)}개 (이미 받은 것은 건너뜀)")
    t0, fails = time.time(), 0
    for i, (d, c) in enumerate(todo, 1):
        try:
            bars = fetch_day(kis, c, d)
            if bars:
                save(out / d / f"{c}.csv", bars)
        except KisError as e:
            fails += 1
            print(f"  실패 {c} {d}: {e}")
            if fails >= 20 and fails > i // 2:
                print("실패가 너무 많아 멈춥니다.")
                return 2
        if i % 50 == 0 or i == len(todo):
            el = time.time() - t0
            print(f"  {i}/{len(todo)}  경과 {el/60:.1f}분, 남은 예상 {el/i*(len(todo)-i)/60:.0f}분", flush=True)
    print("완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
