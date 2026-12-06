"""'하루 N% 이상 오른 종목' 1분봉 수집 목록 만들기 (조회만 함 · 주문 없음).

1) 일봉 모으기 (build): 지난 약 1년치 전 종목 일봉(전일 종가, 시·고·저·종가, 고가·종가 상승률)을
   data/daily_panel.csv 에 저장한다.
   - 2026-03 이후: FinanceDataReader KRX 일별 스냅샷 (백테스트·스윙 봇과 같은 출처)
   - 그 이전과 스냅샷이 빠진 날: KIS 일봉 조회 (원주가)
   - 제외: 코스피·코스닥 보통주만 (ETF·ETN·우선주·스팩·관리종목 제외, bot.universe.static_ok)
2) 목록 만들기 (list): 기준(고가/종가)·주가 범위(전일 종가)·다음 날 포함 여부로 골라
   collect_minutes --list 에 넣을 Date,Code CSV 를 만든다.

사용:
    python -m daytrade.surge_list build
    python -m daytrade.surge_list list --basis high --min-rise 4 --min-price 1000 --max-price 300000 --out daytrade/surge10_high.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from bot.universe import SNAP_URL, static_ok

HERE = Path(__file__).resolve().parent
DAILY = Path("data/daily_panel.csv")   # 1년치 전 종목 일봉 (data/ 는 git 에 안 올라감)
SNAP_DIR = Path("data/krx_daily")
FIRST_DAY = "20251126"   # KIS 서버에 1분봉이 남아 있는 가장 오래된 날 (2026-12-06 확인, 매일 하루씩 지워짐)
LAST_DAY = "20261204"
COLS = ["Date", "Code", "Name", "Market", "prev_close", "open", "high", "low", "close", "amount",
        "high_ret", "close_ret"]


def _f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def snapshot(d: str, http: requests.Session) -> list[dict] | None:
    """d(YYYYMMDD) 스냅샷. 없거나 깨졌으면 None."""
    iso = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    p = SNAP_DIR / f"{iso}.csv"
    if not p.exists():
        r = http.get(SNAP_URL.format(d=iso), timeout=60)
        if r.status_code != 200:
            return None
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
    rows = list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
    if sum(1 for r in rows[:50] if _f(r.get("High")) > 0) < 10:
        return None
    return rows


def calendar(kis) -> list[str]:
    """KODEX 200 일봉으로 FIRST_DAY~LAST_DAY 거래일 목록."""
    days: set[str] = set()
    end = datetime.strptime(LAST_DAY, "%Y%m%d")
    while True:
        start = max(end - timedelta(days=140), datetime.strptime(FIRST_DAY, "%Y%m%d"))
        rows = daily_rows(kis, "069500", start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        days |= {r["date"] for r in rows}
        if start.strftime("%Y%m%d") <= FIRST_DAY:
            break
        end = start - timedelta(days=1)
    return sorted(d for d in days if FIRST_DAY <= d <= LAST_DAY)


def daily_rows(kis, code: str, start: str, end: str) -> list[dict]:
    body, _ = kis._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
                        "FHKST03010100", {
                            "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code,
                            "FID_INPUT_DATE_1": start, "FID_INPUT_DATE_2": end,
                            "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "1"})
    out = []
    for r in body.get("output2", []) or []:
        if not r.get("stck_bsop_date") or _f(r.get("stck_clpr")) <= 0:
            continue
        out.append({"date": r["stck_bsop_date"], "open": _f(r["stck_oprc"]), "high": _f(r["stck_hgpr"]),
                    "low": _f(r["stck_lwpr"]), "close": _f(r["stck_clpr"]),
                    "amount": _f(r.get("acml_tr_pbmn"))})
    return sorted(out, key=lambda x: x["date"])


def surge_row(d, code, name, market, pc, o, h, lo, c, amt) -> dict | None:
    if pc <= 0 or h <= 0:
        return None
    return {"Date": d, "Code": code, "Name": name, "Market": market, "prev_close": int(pc), "open": int(o),
            "high": int(h), "low": int(lo), "close": int(c), "amount": int(amt),
            "high_ret": round((h / pc - 1) * 100, 2), "close_ret": round((c / pc - 1) * 100, 2)}


def build(kis, http: requests.Session, workers: int = 1) -> int:
    days = calendar(kis)
    print(f"거래일 {len(days)}일 ({days[0]} ~ {days[-1]})", flush=True)
    out: list[dict] = []
    missing: list[str] = []
    last_sig = None
    for d in days:
        rows = snapshot(d, http)
        sig = tuple((r.get("Code"), r.get("Close"), r.get("Volume")) for r in rows[:30]) if rows else None
        if rows is None or sig == last_sig:   # 없거나 깨졌거나 전날과 똑같은(갱신 안 된) 스냅샷
            missing.append(d)
            continue
        last_sig = sig
        for r in rows:
            if not static_ok(r):
                continue
            c = _f(r.get("Close"))
            s = surge_row(d, r["Code"], r.get("Name", ""), r.get("Market", ""), c - _f(r.get("Changes")),
                          _f(r.get("Open")), _f(r.get("High")), _f(r.get("Low")), c, _f(r.get("Amount")))
            if s:
                out.append(s)
    print(f"스냅샷으로 {len(days) - len(missing)}일 처리, KIS 일봉으로 받을 날 {len(missing)}일", flush=True)

    # 스냅샷이 없는 날은 KIS 일봉으로. 연속 구간마다 종목당 1번 호출 (구간 ≤ 100거래일).
    groups: list[list[str]] = []
    for d in missing:
        if groups and days.index(d) == days.index(groups[-1][-1]) + 1 and len(groups[-1]) < 95:
            groups[-1].append(d)
        else:
            groups.append([d])
    for g in groups:
        # 종목 목록: 구간 직후(없으면 직전)의 정상 스냅샷
        ref = None
        later = [d for d in days if d > g[-1] and d not in missing] + \
                [d for d in reversed(days) if d < g[0] and d not in missing]
        for d in later:
            ref = snapshot(d, http)
            if ref:
                break
        names = {r["Code"]: (r.get("Name", ""), r.get("Market", "")) for r in ref if static_ok(r)}
        start = (datetime.strptime(g[0], "%Y%m%d") - timedelta(days=10)).strftime("%Y%m%d")
        want = set(g)
        print(f"  KIS 일봉 {g[0]}~{g[-1]} ({len(g)}일): {len(names)}종목 조회 중...", flush=True)
        def one(item):
            code, (name, market) = item
            for attempt in range(5):
                try:
                    return code, name, market, daily_rows(kis, code, start, g[-1])
                except Exception as e:  # noqa: BLE001 - 잠시 쉬었다 다시
                    print(f"    실패 {code} ({attempt + 1}/5): {e}", flush=True)
                    time.sleep(3 * (attempt + 1))
            raise SystemExit(f"{code} 일봉을 받지 못해 멈춥니다. 다시 실행해 주세요.")

        with ThreadPoolExecutor(max_workers=workers) as ex:
            for i, (code, name, market, rows) in enumerate(ex.map(one, sorted(names.items())), 1):
                for prev, cur in zip(rows, rows[1:]):
                    if cur["date"] in want:
                        s = surge_row(cur["date"], code, name, market, prev["close"], cur["open"],
                                      cur["high"], cur["low"], cur["close"], cur["amount"])
                        if s:
                            out.append(s)
                if i % 300 == 0:
                    print(f"    {i}/{len(names)}", flush=True)
    out.sort(key=lambda r: (r["Date"], -r["amount"]))
    with DAILY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(out)
    print(f"저장: {DAILY} ({len(out)}건, 전 종목-일)")
    return 0


def make_list(basis: str, min_rise: float, min_price: float, max_price: float, next_day: bool, out: Path) -> int:
    with DAILY.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    key = "high_ret" if basis == "high" else "close_ret"
    sel = [r for r in rows if _f(r[key]) >= min_rise and min_price <= _f(r["prev_close"]) <= max_price]
    pairs = {(r["Date"], r["Code"]) for r in sel}
    if next_day:
        days = sorted({r["Date"] for r in rows})
        nxt = dict(zip(days, days[1:]))
        pairs |= {(nxt[d], c) for d, c in list(pairs) if d in nxt}
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Code"])
        w.writerows(sorted(pairs))
    print(f"저장: {out} ({len(pairs)}건)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    bp = sub.add_parser("build")
    bp.add_argument("--env-file", default=".env", help="실전 조회용 키는 .env.collect")
    lp = sub.add_parser("list")
    lp.add_argument("--basis", choices=["high", "close"], default="high")
    lp.add_argument("--min-rise", type=float, default=10, help="전일 종가 대비 상승률 하한(%%)")
    lp.add_argument("--min-price", type=float, default=1000)
    lp.add_argument("--max-price", type=float, default=300000)
    lp.add_argument("--next-day", action="store_true", help="급등 다음 거래일도 포함")
    lp.add_argument("--out", default=str(HERE / "surge_list.csv"))
    a = ap.parse_args(argv)
    if a.cmd == "build":
        from bot.config import load_config
        from daytrade.collect_minutes import ReadOnlyKis
        cfg = load_config(a.env_file, require_keys=False)
        kis = ReadOnlyKis(cfg)
        kis.token()
        return build(kis, requests.Session(), workers=3)
    return make_list(a.basis, a.min_rise, a.min_price, a.max_price, a.next_day, Path(a.out))


if __name__ == "__main__":
    sys.exit(main())
