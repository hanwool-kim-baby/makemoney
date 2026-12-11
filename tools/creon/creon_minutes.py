"""대신증권 크레온 플러스로 과거 1분봉을 전 종목 내려받는 도구 (조회만 함 · 주문 기능 없음).

준비물 (자세한 순서는 tools/creon/README.md):
  - 대신증권 크레온 계좌 + 크레온 HTS 를 'CREON PLUS' 로 로그인해 둔 상태
  - 32비트 파이썬 + pywin32 (pip install pywin32)
  - 명령 프롬프트(cmd)를 '관리자 권한으로 실행'

사용 (이 파일이 있는 폴더에서):
  python creon_minutes.py --check            준비 상태 점검 (32비트·관리자·크레온 연결)
  python creon_minutes.py --probe            삼성전자 1종목만 받아서 보관 기간·걸리는 시간 측정
  python creon_minutes.py --count            받을 종목 수만 확인
  python creon_minutes.py                    전 종목 다운로드 (이어받기 가능: 이미 받은 종목은 건너뜀)
  python creon_minutes.py --export LIST.csv  받은 데이터를 단타 백테스트 형식(날짜 폴더/종목.csv)으로 꺼내기

저장 형식
  - 종목별 1개 파일: OUT/A005930.csv.gz  (gzip 압축 CSV, 오래된 순)
    열: date(YYYYMMDD), hhmm(크레온 원래 시각), open, high, low, close, volume(그 1분 거래량),
        amount(그 1분 거래대금, 원)
  - 크레온 분봉 시각은 '봉이 끝난 시각' (09:00~09:01 봉 = 901).
    --export 할 때는 KIS 수집 데이터와 맞추려고 '봉이 시작한 시각'(090000)으로 바꿈. 15:30 종가 봉은 153000 그대로.
  - 가격은 기본값으로 '실제 거래 가격'(수정주가 아님). --adjusted 를 주면 수정주가.

요청 제한
  - 크레온 시세 조회는 '15초에 60회' 정도로 알려져 있음. 이 스크립트는 숫자를 정해 두지 않고,
    크레온이 알려 주는 남은 횟수(GetLimitRemainCount)가 0이 되면 크레온이 알려 주는 시간만큼 기다림.
"""
from __future__ import annotations

import argparse
import csv
import ctypes
import gzip
import os
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "data" / "creon_1m"
DEFAULT_EXPORT_OUT = HERE / "data" / "minutes_creon"

# StockChart 요청 항목 번호 (번호 순서대로 응답이 옴)
FIELDS = [0, 1, 2, 3, 4, 5, 8, 9]  # 날짜, 시간, 시가, 고가, 저가, 종가, 거래량, 거래대금
COLUMNS = ["date", "hhmm", "open", "high", "low", "close", "volume", "amount"]
EXPORT_COLUMNS = ["time", "open", "high", "low", "close", "volume", "amount"]

LT_NONTRADE_REQUEST = 1   # 시세 조회 제한 종류
MARKETS = {"kospi": 1, "kosdaq": 2}
# GetStockSectionKind 값 (크레온 플러스 도움말 기준)
KINDS = {"stock": 1, "etf": 10, "etn": 17}

REQUEST_COUNT = 9_999_999  # '서버가 가진 만큼 전부' 받기 위한 큰 수 (실제 개수는 서버 보관분에서 끝남)


# ---------------------------------------------------------------- 순수 함수 (테스트 가능)

def creon_to_start_time(hhmm: int) -> str:
    """크레온 분봉 시각(봉 끝 시각, 예 901) → 봉 시작 시각 'HHMMSS' (예 '090000').
    15:30 이후(종가 단일가 봉 등)는 그대로 둔다."""
    h, m = divmod(int(hhmm), 100)
    if (h, m) >= (15, 30):
        return f"{h:02d}{m:02d}00"
    total = h * 60 + m - 1
    return f"{total // 60:02d}{total % 60:02d}00"


def normalize_code(code: str) -> str:
    code = code.strip()
    return code if code.startswith("A") else "A" + code.zfill(6)


def normalize_date(d: str) -> str:
    return d.strip().replace("-", "")[:8]


def fetch_all_minutes(chart, wait, code: str, adjusted: bool = False, log=print) -> tuple[list[tuple], int]:
    """한 종목의 1분봉을 서버가 가진 만큼 전부 받는다. (오래된 순 행 목록, 요청 횟수)를 돌려줌.

    chart: CpSysDib.StockChart COM 객체 (테스트에서는 가짜 객체)
    wait:  요청 전에 호출해서 요청 제한이 풀릴 때까지 기다리는 함수
    """
    chart.SetInputValue(0, code)
    chart.SetInputValue(1, ord("2"))            # 개수로 받기
    chart.SetInputValue(4, REQUEST_COUNT)
    chart.SetInputValue(5, FIELDS)
    chart.SetInputValue(6, ord("m"))            # 분봉
    chart.SetInputValue(7, 1)                   # 1분
    chart.SetInputValue(9, ord("1" if adjusted else "0"))  # 수정주가 여부

    rows: list[tuple] = []
    requests = 0
    last_oldest = None
    while True:
        wait()
        retries = 0
        while True:
            chart.BlockRequest()
            requests += 1
            status = chart.GetDibStatus()
            if status == 0:
                break
            retries += 1
            msg = chart.GetDibMsg1()
            if retries >= 3:
                raise RuntimeError(f"통신 오류 [{status}] {msg}")
            log(f"    통신 오류 [{status}] {msg} → 다시 시도 ({retries}/3)")
            time.sleep(retries * 2)
            wait()
        n = chart.GetHeaderValue(3)
        if n <= 0:
            break
        g = chart.GetDataValue
        batch = [tuple(g(c, i) for c in range(len(FIELDS))) for i in range(n)]
        rows.extend(batch)                      # 최신 → 과거 순으로 옴
        oldest = (batch[-1][0], batch[-1][1])
        if oldest == last_oldest:               # 더 과거로 안 가면 끝
            break
        last_oldest = oldest
        if not chart.Continue:
            break
    # 중복 제거 + 오래된 순 정렬
    uniq = {(r[0], r[1]): r for r in rows}
    out = [uniq[k] for k in sorted(uniq)]
    return out, requests


def write_gz_csv(path: Path, rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        w.writerows(rows)
    os.replace(tmp, path)


def export_days(src_dir: Path, list_csv: Path, out_dir: Path, log=print) -> int:
    """(Date, Code) 목록에 있는 종목-일만 out_dir/YYYYMMDD/CODE.csv (KIS 수집과 같은 형식)로 꺼낸다."""
    with open(list_csv, encoding="utf-8-sig") as f:
        pairs = [(normalize_date(r["Date"]), normalize_code(r["Code"])) for r in csv.DictReader(f)]
    by_code: dict[str, set[str]] = {}
    for d, c in pairs:
        by_code.setdefault(c, set()).add(d)
    written = missing = 0
    for code, dates in sorted(by_code.items()):
        src = src_dir / f"{code}.csv.gz"
        if not src.exists():
            missing += len(dates)
            continue
        day_rows: dict[str, list[list[str]]] = {d: [] for d in dates}
        with gzip.open(src, "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = r["date"]
                if d in day_rows:
                    day_rows[d].append([creon_to_start_time(int(r["hhmm"])), r["open"], r["high"],
                                        r["low"], r["close"], r["volume"], r["amount"]])
        for d, rs in day_rows.items():
            if not rs:
                missing += 1
                continue
            p = out_dir / d / f"{code[1:]}.csv"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(EXPORT_COLUMNS)
                w.writerows(sorted(rs))
            written += 1
    log(f"꺼낸 종목-일 {written}개, 데이터 없음 {missing}개 → {out_dir}")
    return written


# ---------------------------------------------------------------- 크레온 연결 (Windows 전용)

class Creon:
    def __init__(self):
        import win32com.client  # pywin32
        self.cybos = win32com.client.Dispatch("CpUtil.CpCybos")
        self.codes = win32com.client.Dispatch("CpUtil.CpCodeMgr")
        self.chart = win32com.client.Dispatch("CpSysDib.StockChart")

    def connected(self) -> bool:
        return bool(self.cybos.IsConnect)

    def wait(self) -> None:
        """남은 조회 횟수가 0이면 크레온이 알려 주는 시간만큼 기다린다."""
        while self.cybos.GetLimitRemainCount(LT_NONTRADE_REQUEST) <= 0:
            ms = self.cybos.LimitRequestRemainTime
            time.sleep(max(int(ms), 50) / 1000)

    def universe(self, markets: list[str], kinds: list[str]) -> list[tuple[str, str, str]]:
        want = {KINDS[k] for k in kinds}
        out = []
        for m in markets:
            for code in self.codes.GetStockListByMarket(MARKETS[m]):
                if self.codes.GetStockSectionKind(code) in want:
                    out.append((code, self.codes.CodeToName(code), m))
        return out


def check_env(verbose=True) -> bool:
    ok = True
    bits = struct.calcsize("P") * 8
    if bits != 32:
        print(f"✗ 지금 파이썬은 {bits}비트입니다. 크레온 플러스는 32비트 파이썬에서만 됩니다.")
        ok = False
    elif verbose:
        print("✓ 32비트 파이썬")
    try:
        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        admin = False
    if not admin:
        print("✗ 관리자 권한이 아닙니다. 명령 프롬프트를 '관리자 권한으로 실행'해서 다시 해 주세요.")
        ok = False
    elif verbose:
        print("✓ 관리자 권한")
    if not ok:
        return False
    try:
        c = Creon()
    except ImportError:
        print("✗ pywin32 가 없습니다:  python -m pip install pywin32")
        return False
    except Exception as e:
        print(f"✗ 크레온 플러스 객체를 못 만들었습니다 ({e}). 크레온 HTS 가 설치돼 있는지 확인해 주세요.")
        return False
    if not c.connected():
        print("✗ 크레온 플러스에 연결돼 있지 않습니다. 크레온을 'CREON PLUS' 로 로그인한 뒤 다시 해 주세요.")
        return False
    if verbose:
        print("✓ 크레온 플러스 연결됨")
    return True


def fmt_h(sec: float) -> str:
    return f"{sec / 3600:.1f}시간" if sec >= 3600 else f"{sec / 60:.0f}분"


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="크레온 플러스 1분봉 전 종목 다운로드 (조회만)")
    ap.add_argument("--check", action="store_true", help="준비 상태만 점검")
    ap.add_argument("--probe", action="store_true", help="삼성전자 1종목으로 보관 기간·속도 측정")
    ap.add_argument("--count", action="store_true", help="받을 종목 수만 출력")
    ap.add_argument("--export", default="", help="Date,Code 목록 CSV → 날짜 폴더 형식으로 꺼내기")
    ap.add_argument("--export-out", default=str(DEFAULT_EXPORT_OUT))
    ap.add_argument("--markets", default="kospi,kosdaq", help="kospi,kosdaq 중 선택")
    ap.add_argument("--kinds", default="stock",
                    help="종류: stock(주권: 보통주·우선주·스팩 등), etf, etn. 여러 개는 쉼표로")
    ap.add_argument("--no-preferred", action="store_true", help="우선주 제외 (종목코드 끝자리가 0이 아닌 것)")
    ap.add_argument("--no-spac", action="store_true", help="스팩 제외 (이름에 '스팩' 포함)")
    ap.add_argument("--codes", default="", help="이 종목만 받기 (예: 005930,000660)")
    ap.add_argument("--adjusted", action="store_true", help="수정주가로 받기 (기본: 실제 거래 가격)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="저장 폴더")
    a = ap.parse_args(argv)
    out = Path(a.out)

    if a.export:
        export_days(out, Path(a.export), Path(a.export_out))
        return 0

    if not check_env(verbose=a.check or a.probe):
        return 2
    if a.check:
        print("준비 완료. 다음:  python creon_minutes.py --probe")
        return 0
    cr = Creon()

    if a.probe:
        t0 = time.time()
        rows, req = fetch_all_minutes(cr.chart, cr.wait, "A005930", a.adjusted)
        sec = time.time() - t0
        if not rows:
            print("✗ 데이터를 못 받았습니다. 크레온 로그인 상태를 확인해 주세요.")
            return 3
        days = len({r[0] for r in rows})
        print(f"삼성전자 1분봉 {len(rows):,}개, {days}거래일 ({rows[0][0]} ~ {rows[-1][0]})")
        print(f"요청 {req}회, 걸린 시간 {sec:.0f}초")
        n = len(cr.universe(a.markets.split(","), a.kinds.split(",")))
        print(f"받을 종목 {n:,}개 기준 예상: 약 {fmt_h(sec * n)} "
              f"(거래가 적은 종목은 더 빨리 끝나므로 실제로는 이보다 짧을 수 있음)")
        tmp = out / "_probe_A005930.csv.gz"
        write_gz_csv(tmp, rows)
        size = tmp.stat().st_size
        tmp.unlink()
        print(f"압축 저장 크기: 이 종목 {size / 1e6:.1f}MB → 전체 최대 약 {size * n / 1e9:.0f}GB")
        return 0

    if a.codes:
        targets = [(normalize_code(c), "", "") for c in a.codes.split(",") if c.strip()]
    else:
        targets = cr.universe(a.markets.split(","), a.kinds.split(","))
        if a.no_preferred:
            targets = [t for t in targets if t[0][-1] == "0"]
        if a.no_spac:
            targets = [t for t in targets if "스팩" not in t[1]]
    if a.count:
        print(f"받을 종목 {len(targets):,}개 ({a.markets}, 종류 {a.kinds})")
        return 0

    todo = [t for t in targets if not (out / f"{t[0]}.csv.gz").exists()]
    print(f"[크레온 1분봉] 전체 {len(targets):,}종목 중 남은 {len(todo):,}종목 (이미 받은 종목은 건너뜀)")
    print(f"저장 폴더: {out}   (중간에 꺼도 다시 실행하면 이어서 받음)")
    out.mkdir(parents=True, exist_ok=True)
    fail_log = out / "_failed.txt"
    t0 = time.time()
    for i, (code, name, _m) in enumerate(todo, 1):
        if not cr.connected():
            print("✗ 크레온 연결이 끊겼습니다. 크레온을 다시 로그인한 뒤 같은 명령을 다시 실행하면 이어서 받습니다.")
            return 4
        try:
            rows, req = fetch_all_minutes(cr.chart, cr.wait, code, a.adjusted)
            write_gz_csv(out / f"{code}.csv.gz", rows)
            first = rows[0][0] if rows else "-"
            msg = f"{len(rows):,}개 ({first}~)"
        except Exception as e:  # 한 종목 실패는 기록하고 다음으로
            with open(fail_log, "a", encoding="utf-8") as f:
                f.write(f"{code}\t{name}\t{e}\n")
            msg = f"실패: {e}"
        el = time.time() - t0
        print(f"  {i}/{len(todo)} {code} {name} {msg} | 경과 {fmt_h(el)}, 남은 예상 {fmt_h(el / i * (len(todo) - i))}",
              flush=True)
    print("완료. 실패한 종목이 있으면 _failed.txt 를 보고, 같은 명령을 다시 실행하면 그 종목만 다시 받습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
