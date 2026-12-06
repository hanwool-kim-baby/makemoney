"""종목 유니버스 (02 문서 2절) 만들기.

전종목 일별 스냅샷(FinanceDataReader 의 KRX 캐시, 백테스트와 같은 출처)으로 시총·거래대금·관리종목 등을
먼저 거른다. 실제 매수 직전에는 KIS 현재가 조회로 거래정지·투자경고/위험·관리종목을 다시 확인한다.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import date, timedelta
from pathlib import Path

import requests

from .strategy import PARAMS

log = logging.getLogger(__name__)

SNAP_URL = "https://raw.githubusercontent.com/FinanceData/fdr_krx_data_cache/refs/heads/master/data/listing/krx/{d}.csv"


def _fetch_snapshot(d: date, cache: Path, http: requests.Session) -> list[dict] | None:
    p = cache / f"{d.isoformat()}.csv"
    if p.exists():
        text = p.read_text(encoding="utf-8-sig")
    else:
        try:
            r = http.get(SNAP_URL.format(d=d.isoformat()), timeout=30)
        except requests.RequestException as e:
            log.warning("스냅샷 다운로드 실패 %s: %s", d, e)
            return None
        if r.status_code != 200:
            return None
        text = r.content.decode("utf-8-sig")
        cache.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    return rows or None


def _f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def static_ok(row: dict) -> bool:
    """시장·종목 종류 필터: 코스피/코스닥 보통주, 스팩·관리종목 제외 (우선주는 코드 끝자리가 0이 아님)."""
    code, name, dept = row.get("Code", ""), row.get("Name", ""), row.get("Dept", "") or ""
    return (row.get("Market") in ("KOSPI", "KOSDAQ") and len(code) == 6 and code.endswith("0")
            and "스팩" not in name and "SPAC" not in name.upper()
            and not any(k in dept for k in ("관리", "SPAC", "투자주의환기")))


def build_universe(today: date, cache: Path, http: requests.Session | None = None,
                   lookback_days: int = 20, p: dict = PARAMS) -> list[dict]:
    """today 이전 최근 lookback_days 거래일 스냅샷으로 유니버스를 만든다.

    반환: [{code, name, market}] (20일 평균 거래대금 내림차순)
    """
    http = http or requests.Session()
    snaps: list[list[dict]] = []
    d = today - timedelta(days=1)
    tries = 0
    while len(snaps) < lookback_days and tries < 45:
        if d.weekday() < 5:
            rows = _fetch_snapshot(d, cache, http)
            if rows:
                snaps.append(rows)
        d -= timedelta(days=1)
        tries += 1
    if len(snaps) < lookback_days:
        raise RuntimeError(f"스냅샷이 부족합니다 ({len(snaps)}/{lookback_days}일)")
    latest = {r["Code"]: r for r in snaps[0]}
    amounts: dict[str, list[float]] = {}
    for rows in snaps:
        for r in rows:
            amounts.setdefault(r["Code"], []).append(_f(r.get("Amount")))
    out = []
    for code, r in latest.items():
        if not static_ok(r):
            continue
        close, marcap = _f(r.get("Close")), _f(r.get("Marcap"))
        a = amounts.get(code, [])
        avg = sum(a) / len(a) if len(a) == lookback_days else 0.0
        if (marcap >= p["min_marcap"] and avg >= p["min_avg_amount"]
                and p["price_min"] * 0.7 <= close <= p["price_max"] * 1.3):  # 가격은 당일 변동 여유를 둠
            out.append(dict(code=code, name=r.get("Name", ""), market=r.get("Market", ""), avg_amount=avg))
    out.sort(key=lambda x: -x["avg_amount"])
    log.info("유니버스 %d 종목 (기준일 %s)", len(out), d)
    return out
