"""매일 장 마감 뒤 자료 쌓기 (KIS 조회만 · 주문 없음).

과거 자료를 구할 수 없는 것들을 오늘부터 매일 모은다 (급등주 무릎매매 K15·K16 검증용, D-072).
  ① 대상 종목의 그날 뉴스·공시 제목 (작성 시각 포함)      → data/archive/YYYYMMDD/news.csv
  ② 대상 종목의 그날 1분봉                              → data/minutes/YYYYMMDD/CODE.csv (기존 수집과 같은 형식)
  ③ 코스피(0001)·코스닥(1001) 실제 지수 1분봉            → data/archive/YYYYMMDD/index_0001.csv, index_1001.csv
  ④ 전 종목 그날 시세·경고 상태 (투자주의/경고/위험, 관리, 거래정지 등) → data/archive/YYYYMMDD/snapshot.csv
     + KIS 종목 마스터 원본 파일                          → data/archive/YYYYMMDD/master/

대상 종목: 그날 장중 고가가 전일 종가(기준가) 대비 +MIN_HIGH_PCT% 이상, 전일 종가 MIN_PRICE~MAX_PRICE,
          주식(ST)만, 우선주·스팩 제외. 기본값은 사용자 확정값 (D-073).

사용 (저장소 폴더, 조회용 키 파일 지정):
    python -m daytrade.daily_archive --env-file .env.collect            # 오늘치 전부
    python -m daytrade.daily_archive --env-file .env.collect --news-probe 20251201 005930
        # 과거 날짜 뉴스 제목이 나오는지 시험 (얼마나 지난 것까지 주는지 확인용)
    python -m daytrade.daily_archive --env-file .env.collect --skip-minutes   # 1분봉은 빼고
이미 받은 파일은 건너뛰므로 중간에 꺼도 다시 실행하면 이어서 받음.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from bot.config import load_config
from bot.kis import KisClient, KisError
from daytrade.collect_minutes import fetch_day, save

# ---- 사용자 확정값 (D-073) ----
MIN_HIGH_PCT = 4.0        # 그날 고가가 전일 종가 대비 이 % 이상
MIN_PRICE = 1_000         # 전일 종가 하한 (원)
MAX_PRICE = 300_000       # 전일 종가 상한 (원)

MASTER_URLS = {
    "kospi": ("https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip", 228),
    "kosdaq": ("https://new.real.download.dws.co.kr/common/master/kosdaq_code.mst.zip", 222),
}
PRICE_PATH, PRICE_TR = "/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100"
NEWS_PATH, NEWS_TR = "/uapi/domestic-stock/v1/quotations/news-title", "FHKST01011800"
INDEX_PATH, INDEX_TR = "/uapi/domestic-stock/v1/quotations/inquire-time-indexchartprice", "FHKUP03500200"

SNAP_FIELDS = {  # KIS 응답 이름 → 저장 이름
    "stck_sdpr": "prev_close", "stck_oprc": "open", "stck_hgpr": "high", "stck_lwpr": "low",
    "stck_prpr": "close", "prdy_ctrt": "chg_pct", "acml_vol": "volume", "acml_tr_pbmn": "amount",
    "hts_avls": "mcap_eok", "mrkt_warn_cls_code": "market_warn", "invt_caful_yn": "invest_caution",
    "mang_issu_cls_code": "managed", "temp_stop_yn": "halted", "short_over_yn": "short_overheat",
    "sltr_yn": "liquidation", "vi_cls_code": "vi",
}
NEWS_FIELDS = ["date", "time", "code", "title", "source", "provider", "category", "serial",
               "codes"]
INDEX_FIELDS = ["time", "open", "high", "low", "close", "volume", "amount"]


# ---------- 종목 마스터 ----------
def parse_master(raw: bytes, tail: int) -> list[dict]:
    """KIS 종목 마스터(.mst) → [{code, name, group}]. 형식은 KIS 공식 예제(stocks_info)와 같음."""
    out = []
    # splitlines() 는 \x1c 같은 제어문자에서도 줄을 끊어 고정폭이 깨지므로 \n 으로만 나눈다.
    # 공식 예제는 파일을 줄 단위로 읽어 줄바꿈까지 길이에 넣으므로 똑같이 맞춘다.
    for row in raw.decode("cp949", errors="replace").split("\n"):
        row = row.rstrip("\r") + "\n"
        if len(row) <= tail:
            continue
        head, part2 = row[: len(row) - tail], row[-tail:]
        code = head[0:9].strip()
        name = head[21:].strip()
        out.append({"code": code, "name": name, "group": part2[0:2]})
    return out


def download_masters(dest: Path) -> list[dict]:
    dest.mkdir(parents=True, exist_ok=True)
    stocks = []
    for market, (url, tail) in MASTER_URLS.items():
        zpath = dest / f"{market}_code.mst.zip"
        if not zpath.exists():
            with urllib.request.urlopen(url, timeout=60) as r:
                zpath.write_bytes(r.read())
        with zipfile.ZipFile(zpath) as z:
            raw = z.read(z.namelist()[0])
        for s in parse_master(raw, tail):
            s["market"] = market
            stocks.append(s)
    return stocks


def is_common_stock(s: dict) -> bool:
    """주식(ST)만, 우선주(코드 끝자리 0 아님)·스팩 제외."""
    c = s["code"]
    return (s["group"] == "ST" and len(c) == 6 and c.isdigit() and c.endswith("0")
            and "스팩" not in s["name"] and "SPAC" not in s["name"].upper())


# ---------- ④ 전 종목 시세·경고 상태 ----------
def snapshot_row(kis: KisClient, s: dict) -> dict:
    body, _ = kis._call("GET", PRICE_PATH, PRICE_TR, {"FID_COND_MRKT_DIV_CODE": "J",
                                                      "FID_INPUT_ISCD": s["code"]})
    o = body.get("output", {}) or {}
    row = {"code": s["code"], "name": s["name"], "market": s["market"]}
    row.update({v: o.get(k, "") for k, v in SNAP_FIELDS.items()})
    return row


def in_universe(r: dict, min_high_pct=MIN_HIGH_PCT, min_price=MIN_PRICE, max_price=MAX_PRICE) -> bool:
    try:
        pc, hi = float(r["prev_close"]), float(r["high"])
    except (TypeError, ValueError):
        return False
    if pc <= 0 or hi <= 0 or not (min_price <= pc <= max_price):
        return False
    return (hi / pc - 1) * 100 >= min_high_pct


# ---------- ① 뉴스·공시 제목 ----------
def fetch_news(kis: KisClient, code: str, date: str, max_pages: int = 20) -> list[dict]:
    """그 종목의 date(YYYYMMDD) 하루 제목. KIS는 지정 시각 이전 것부터 거꾸로 준다."""
    out, seen = [], set()
    hour, tr_cont = "0000235959", ""
    for _ in range(max_pages):
        body, headers = kis._call("GET", NEWS_PATH, NEWS_TR, {
            "FID_NEWS_OFER_ENTP_CODE": "", "FID_COND_MRKT_CLS_CODE": "", "FID_INPUT_ISCD": code,
            "FID_TITL_CNTT": "", "FID_INPUT_DATE_1": "00" + date, "FID_INPUT_HOUR_1": hour,
            "FID_RANK_SORT_CLS_CODE": "", "FID_INPUT_SRNO": ""}, tr_cont=tr_cont)
        rows = body.get("output") or body.get("output1") or []
        if isinstance(rows, dict):
            rows = [rows]
        older, new = False, 0
        for r in rows:
            d = r.get("data_dt", "")
            if d < date:
                older = True
                continue
            if d > date:
                continue
            key = r.get("cntt_usiq_srno") or (d, r.get("data_tm"), r.get("hts_pbnt_titl_cntt"))
            if key in seen:
                continue
            seen.add(key)
            new += 1
            out.append({
                "date": d, "time": r.get("data_tm", ""), "code": code,
                "title": r.get("hts_pbnt_titl_cntt", ""), "source": r.get("dorg", ""),
                "provider": r.get("news_ofer_entp_code", ""), "category": r.get("news_lrdv_code", ""),
                "serial": r.get("cntt_usiq_srno", ""),
                "codes": " ".join(x for x in (r.get(f"iscd{i}", "").strip() for i in range(1, 6)) if x),
            })
        if older or not rows or not new:
            break
        if _tr_cont(headers) in ("M", "F"):
            tr_cont = "N"
        else:
            # 연속조회 표시가 없으면 이번 쪽에서 가장 이른 시각부터 다시 요청 (같은 제목은 위에서 걸러짐)
            earliest = min(r.get("data_tm", "") for r in rows if r.get("data_dt") == date)
            if not earliest or "0000" + earliest == hour:
                break
            hour, tr_cont = "0000" + earliest, ""
    out.sort(key=lambda x: x["time"])
    return out


# ---------- ③ 지수 1분봉 ----------
def fetch_index_minutes(kis: KisClient, index_code: str, date: str, max_pages: int = 10) -> list[dict]:
    bars, tr_cont = {}, ""
    for _ in range(max_pages):
        body, headers = kis._call("GET", INDEX_PATH, INDEX_TR, {
            "FID_COND_MRKT_DIV_CODE": "U", "FID_ETC_CLS_CODE": "0", "FID_INPUT_ISCD": index_code,
            "FID_INPUT_HOUR_1": "60", "FID_PW_DATA_INCU_YN": "N"}, tr_cont=tr_cont)
        rows = body.get("output2", []) or []
        new = 0
        for r in rows:
            t = r.get("stck_cntg_hour", "")
            # 888888·999999 처럼 KIS가 붙이는 장 마감 요약 줄은 실제 시각이 아니므로 뺀다
            if r.get("stck_bsop_date") != date or not t or t in bars or t >= "240000":
                continue
            new += 1
            bars[t] = {"time": t, "open": r.get("bstp_nmix_oprc"), "high": r.get("bstp_nmix_hgpr"),
                       "low": r.get("bstp_nmix_lwpr"), "close": r.get("bstp_nmix_prpr"),
                       "volume": r.get("cntg_vol"), "amount": r.get("acml_tr_pbmn")}
        if not new or _tr_cont(headers) not in ("M", "F"):
            break
        tr_cont = "N"
    return [bars[t] for t in sorted(bars)]


def merge_bars(old: list[dict], new: list[dict]) -> list[dict]:
    """같은 시각은 새 것으로, 시각 순 정렬."""
    bars = {b["time"]: b for b in old if b["time"] < "240000"}
    bars.update({b["time"]: b for b in new})
    return [bars[t] for t in sorted(bars)]


def save_index_minutes(kis: KisClient, arch: Path, date: str) -> None:
    """KIS는 한 번에 최근 약 100분만 주므로, 장중 여러 번 실행해 파일에 합친다 (--index-only)."""
    for ic in ("0001", "1001"):
        p = arch / f"index_{ic}.csv"
        try:
            bars = fetch_index_minutes(kis, ic, date)
        except KisError as e:
            print(f"지수 {ic} 실패: {e}")
            continue
        old = read_csv(p) if p.exists() else []
        merged = merge_bars(old, bars)
        write_csv(p, merged, INDEX_FIELDS)
        span = f"{merged[0]['time']}~{merged[-1]['time']}" if merged else "-"
        print(f"지수 {ic} 1분봉 이번 {len(bars)}개, 합계 {len(merged)}개 ({span})")


def _tr_cont(headers: dict) -> str:
    for k, v in headers.items():
        if k.lower() == "tr_cont":
            return v
    return ""


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=".env", help="KIS 키 파일 (조회용 .env.collect 권장)")
    ap.add_argument("--date", default="", help="YYYYMMDD (기본: 오늘). 지수 1분봉·시세는 오늘치만 받을 수 있음")
    ap.add_argument("--out", default="data")
    ap.add_argument("--skip-minutes", action="store_true")
    ap.add_argument("--skip-news", action="store_true")
    ap.add_argument("--rate", type=float, default=0,
                    help="초당 호출 수 (기본: 실전 15). 1년치 수집과 같은 키로 동시에 돌리면 5 정도로 낮추기")
    ap.add_argument("--index-only", action="store_true",
                    help="지수 1분봉만 받아 합치기 (장중에도 실행 가능, 호출 몇 건)")
    ap.add_argument("--news-probe", nargs=2, metavar=("YYYYMMDD", "CODE"),
                    help="과거 날짜 뉴스 제목이 나오는지 시험")
    a = ap.parse_args(argv)

    cfg = load_config(a.env_file, require_keys=False)
    if not cfg.app_key:
        print(f"{a.env_file} 에 KIS_APP_KEY 가 없습니다.")
        return 2
    kis = KisClient(cfg)
    if a.rate > 0:
        kis._min_interval = 1.0 / a.rate
    print(f"[장 마감 자료 쌓기] 서버: {'모의' if cfg.is_paper else '실전'} (조회만, 주문 없음)")

    if a.news_probe:
        d, c = a.news_probe
        try:
            news = fetch_news(kis, c, d)
        except KisError as e:
            print(f"실패: {e}")
            return 2
        try:  # 날짜를 무시하고 최신 것만 주는지도 보이도록, 첫 쪽에 실제로 온 날짜 범위를 같이 출력
            body, _ = kis._call("GET", NEWS_PATH, NEWS_TR, {
                "FID_NEWS_OFER_ENTP_CODE": "", "FID_COND_MRKT_CLS_CODE": "", "FID_INPUT_ISCD": c,
                "FID_TITL_CNTT": "", "FID_INPUT_DATE_1": "00" + d, "FID_INPUT_HOUR_1": "0000235959",
                "FID_RANK_SORT_CLS_CODE": "", "FID_INPUT_SRNO": ""})
            raw = body.get("output") or body.get("output1") or []
            raw = [raw] if isinstance(raw, dict) else raw
            dts = sorted({r.get("data_dt", "") for r in raw})
            print(f"첫 쪽 {len(raw)}건, 날짜 범위 {dts[0] if dts else '-'} ~ {dts[-1] if dts else '-'}")
        except KisError as e:
            print(f"첫 쪽 확인 실패: {e}")
        print(f"{c} {d} 그날 제목 {len(news)}건")
        for n in news[:10]:
            print(f"  {n['time']} [{n['source']}] {n['title']}")
        return 0

    now = datetime.now()
    date = a.date or now.strftime("%Y%m%d")
    if a.index_only:
        save_index_minutes(kis, Path(a.out) / "archive" / date, date)
        return 0
    if not a.date and now.weekday() < 5 and "0800" <= now.strftime("%H%M") < "1540":
        print("장중(08:00~15:40)에는 실행하지 않습니다. 장 마감 뒤에 다시 실행하세요.")
        return 0
    root = Path(a.out)
    arch = root / "archive" / date
    t0 = time.time()

    # 휴장일 확인: 오늘 날짜의 코스피 지수 1분봉이 하나도 없으면 휴장일로 보고 끝낸다.
    if not a.date:
        try:
            first = fetch_index_minutes(kis, "0001", date, max_pages=1)
        except KisError as e:
            print(f"지수 확인 실패: {e}")
            return 2
        if not first:
            print(f"{date}: 오늘 지수 1분봉이 없어 끝냅니다 (휴장일이거나 장 시작 전).")
            return 0

    # ④ 마스터 + 전 종목 시세·경고 상태
    snap_path = arch / "snapshot.csv"
    if snap_path.exists():
        snap = read_csv(snap_path)
        print(f"전 종목 시세: 이미 있음 ({len(snap)}종목)")
    else:
        try:
            stocks = [s for s in download_masters(arch / "master") if is_common_stock(s)]
        except OSError as e:
            print(f"종목 마스터 다운로드 실패: {e}")
            return 2
        print(f"전 종목 시세·경고 상태 받는 중: {len(stocks)}종목")
        snap, fails = [], 0
        for i, s in enumerate(stocks, 1):
            try:
                snap.append(snapshot_row(kis, s))
            except KisError as e:
                fails += 1
                print(f"  실패 {s['code']}: {e}")
            if i % 500 == 0:
                print(f"  {i}/{len(stocks)}", flush=True)
        if fails > len(stocks) // 2:
            print("실패가 너무 많아 멈춥니다.")
            return 2
        write_csv(snap_path, snap, ["code", "name", "market", *SNAP_FIELDS.values()])

    targets = [r["code"] for r in snap if in_universe(r)]
    write_csv(arch / "targets.csv", [{"code": c} for c in targets], ["code"])
    print(f"대상 종목 (고가 +{MIN_HIGH_PCT:g}% 이상, 전일 종가 {MIN_PRICE:,}~{MAX_PRICE:,}원): {len(targets)}개")

    # ③ 지수 1분봉
    save_index_minutes(kis, arch, date)

    # ① 뉴스·공시 제목
    if not a.skip_news and not (arch / "news.csv").exists():
        allnews = []
        for c in targets:
            try:
                allnews += fetch_news(kis, c, date)
            except KisError as e:
                print(f"  뉴스 실패 {c}: {e}")
        write_csv(arch / "news.csv", allnews, NEWS_FIELDS)
        print(f"뉴스·공시 제목 {len(allnews)}건")

    # ② 대상 종목 1분봉
    if not a.skip_minutes:
        got = 0
        for c in targets:
            p = root / "minutes" / date / f"{c}.csv"
            if p.exists():
                continue
            try:
                bars = fetch_day(kis, c, date)
                if bars:
                    save(p, bars)
                    got += 1
            except KisError as e:
                print(f"  1분봉 실패 {c}: {e}")
        print(f"1분봉 새로 받음: {got}종목")

    print(f"완료 ({(time.time() - t0) / 60:.1f}분)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
