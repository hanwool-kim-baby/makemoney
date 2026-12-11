"""받은 1분봉을 프로젝트 파일 한도(파일당 20MB) 안으로 나눠 압축한다.

사용:
    python -m daytrade.pack_minutes --list daytrade/surge20_list.csv,daytrade/index_minutes.csv --tag surge20
    → data/upload/minutes_surge20_part01.zip ... (zip 안 경로: minutes/YYYYMMDD/CODE.csv, 날짜순)
"""
from __future__ import annotations

import argparse
import csv
import sys
import zipfile
from pathlib import Path

LIMIT = 19_000_000


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", required=True, help="Date,Code CSV (쉼표로 여러 개)")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--src", default="data/minutes")
    ap.add_argument("--out", default="data/upload")
    a = ap.parse_args(argv)

    pairs: set[tuple[str, str]] = set()
    for p in a.list.split(","):
        with open(p, encoding="utf-8") as f:
            pairs |= {(r["Date"], r["Code"]) for r in csv.DictReader(f)}
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = [src / d / f"{c}.csv" for d, c in sorted(pairs) if (src / d / f"{c}.csv").exists()]
    print(f"목록 {len(pairs)}건 중 받은 파일 {len(files)}개")

    part, size, z = 0, 0, None
    for fp in files:
        if z is None or size > LIMIT:
            if z:
                z.close()
            part += 1
            z = zipfile.ZipFile(out / f"minutes_{a.tag}_part{part:02d}.zip", "w", zipfile.ZIP_LZMA)
            size = 0
        arc = f"minutes/{fp.parent.name}/{fp.name}"
        z.write(fp, arc)
        size += z.getinfo(arc).compress_size
    if z:
        z.close()
    print(f"압축 {part}개 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
