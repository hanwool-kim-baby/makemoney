"""+4% 1분봉(minutes_s4 zip) → 하이킨아시 백테스트용 하루 단위 pickle.

가격 보정은 무릎매매 분석 결과(days_all.parquet: 공식 기준가 base, 수정주가 배율 scale, 우선주·스팩 표시)를 그대로 씀.
- 전일 종가 = 공식 기준가(base), 가격 = KIS 1분봉 × scale
- 우선주·스팩 제외, 기준가 1,000~300,000원, 하루 봉 60개 이상
- 09:00~09:59 1분봉 종가가 기준가 +4% 이상인 적이 있는 종목만 (그 외는 후보가 될 수 없음 → 결과 같음, 속도용)
사용: python -m daytrade.ha.prep_s4 --raw /tmp/ha_raw/minutes --days days_all.parquet --out /tmp/ha_days
"""
from __future__ import annotations

import argparse
import csv
import pickle
from multiprocessing import Pool
from pathlib import Path

import pandas as pd


def read(path: Path, scale: float):
    out = []
    with path.open() as f:
        for r in csv.DictReader(f):
            t = r["time"].zfill(6)
            if not ("090000" <= t <= "153000"):
                continue
            try:
                o, h, l, c = (float(r[k]) * scale for k in ("open", "high", "low", "close"))
                v = float(r["volume"] or 0) / scale
            except (TypeError, ValueError):
                continue
            if min(o, h, l, c) > 0:
                out.append((t, o, h, l, c, v))
    out.sort()
    return out


def work(args):
    raw, out, date, rows = args
    day = {}
    for code, base, scale in rows:
        p = raw / date / f"{code}.csv"
        if not p.exists():
            continue
        b = read(p, scale)
        if len(b) < 60:
            continue
        if not any(x[0] < "100000" and x[4] >= base * 1.04 for x in b):
            continue
        day[code] = (base, b)
    mk = {}
    for code in ("229200", "069500"):
        p = raw / date / f"{code}.csv"
        if p.exists():
            mk[code] = read(p, 1.0)
    with (out / f"{date}.pkl").open("wb") as f:
        pickle.dump({"stocks": day, "market": mk}, f)
    return date, len(day)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--days", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--price-min", type=float, default=1000)
    ap.add_argument("--price-max", type=float, default=300000)
    a = ap.parse_args(argv)
    D = pd.read_parquet(a.days, columns=["date", "code", "pref", "spac", "base", "scale"])
    D = D[~D.pref.astype(bool) & ~D.spac.astype(bool) & D.base.between(a.price_min, a.price_max)]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(Path(a.raw), out, d, list(zip(g.code, g.base.astype(float), g.scale.astype(float))))
            for d, g in D.groupby("date")]
    with Pool(4) as p:
        n = 0
        for d, k in p.imap_unordered(work, jobs):
            n += k
    print(f"{len(jobs)}일, 후보 가능 종목-일 {n}")


if __name__ == "__main__":
    main()
