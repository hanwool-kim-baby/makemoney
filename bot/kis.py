"""한국투자증권 KIS Open API REST 클라이언트 (국내주식, 필요한 것만).

엔드포인트·TR ID 는 공식 예제(github.com/koreainvestment/open-trading-api, examples_llm/domestic_stock)를 따랐다.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

from .config import PAPER_URL, REAL_URL, Config, ConfigError
from .strategy import DailyHistory, Quote

log = logging.getLogger(__name__)


class KisError(RuntimeError):
    def __init__(self, msg: str, code: str = ""):
        super().__init__(msg)
        self.code = code


# 종목 상태 구분 코드 중 매수 제외: 51 관리종목, 52 투자위험, 53 투자경고, 58 거래정지, 59 단기과열 (D-035)
BAD_STAT_CODES = {"51", "52", "53", "58", "59"}
# 상태 판단에 꼭 필요한 필드. 하나라도 없으면 '상태를 못 받음'으로 보고 매수 차단 (D-035)
STATUS_FIELDS = ("iscd_stat_cls_code", "mrkt_warn_cls_code", "temp_stop_yn", "vi_cls_code")
# 시장경고코드: 02 투자경고, 03 투자위험
BAD_WARN_CODES = {"02", "03"}


def _num(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


class KisClient:
    def __init__(self, cfg: Config, session: requests.Session | None = None):
        # 실전 도메인 이중 차단: 설정이 paper 인데 실전 URL 이면 거부
        if cfg.base_url == REAL_URL and cfg.env != "real":
            raise ConfigError("실전 도메인은 KIS_ENV=real 설정 없이 쓸 수 없습니다.")
        if cfg.env == "paper" and cfg.base_url != PAPER_URL:
            raise ConfigError("모의투자 설정에는 모의투자 도메인만 쓸 수 있습니다.")
        self.cfg = cfg
        self.http = session or requests.Session()
        self._token: str | None = None
        self._token_exp: datetime | None = None
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._min_interval = 1.0 / cfg.rate_per_sec
        self._token_file = cfg.data_dir / f"token_{cfg.env}.json"

    # ---------- 공통 ----------
    def _tr(self, paper_id: str, real_id: str) -> str:
        return paper_id if self.cfg.is_paper else real_id

    def _throttle(self):
        with self._lock:
            wait = self._last_call + self._min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def token(self) -> str:
        now = datetime.now()
        if self._token and self._token_exp and now < self._token_exp - timedelta(minutes=10):
            return self._token
        if self._token_file.exists():
            try:
                d = json.loads(self._token_file.read_text())
                exp = datetime.fromisoformat(d["expires"])
                if now < exp - timedelta(minutes=10):
                    self._token, self._token_exp = d["token"], exp
                    return self._token
            except (ValueError, KeyError):
                pass
        # 토큰 발급은 1분에 1회로 제한되므로 파일에 저장해 재사용한다.
        r = self.http.post(f"{self.cfg.base_url}/oauth2/tokenP", timeout=10, json={
            "grant_type": "client_credentials", "appkey": self.cfg.app_key, "appsecret": self.cfg.app_secret})
        if r.status_code != 200:
            raise KisError(f"토큰 발급 실패 HTTP {r.status_code}: {r.text[:200]}")
        d = r.json()
        self._token = d["access_token"]
        self._token_exp = now + timedelta(seconds=int(d.get("expires_in", 86400)))
        self._token_file.parent.mkdir(parents=True, exist_ok=True)
        self._token_file.write_text(json.dumps({"token": self._token, "expires": self._token_exp.isoformat()}))
        os.chmod(self._token_file, 0o600)
        return self._token

    def _call(self, method: str, path: str, tr_id: str, params: dict, tr_cont: str = "",
              retries: int = 3) -> tuple[dict, dict]:
        for attempt in range(retries + 1):
            self._throttle()
            headers = {
                "content-type": "application/json; charset=utf-8",
                "authorization": f"Bearer {self.token()}",
                "appkey": self.cfg.app_key, "appsecret": self.cfg.app_secret,
                "tr_id": tr_id, "custtype": "P", "tr_cont": tr_cont,
            }
            url = f"{self.cfg.base_url}{path}"
            try:
                if method == "GET":
                    r = self.http.get(url, headers=headers, params=params, timeout=10)
                else:
                    r = self.http.post(url, headers=headers, data=json.dumps(params), timeout=10)
            except requests.RequestException as e:
                if attempt < retries:
                    time.sleep(1 + attempt)
                    continue
                raise KisError(f"네트워크 오류: {e}") from e
            body = r.json() if r.content else {}
            code = body.get("msg_cd", "")
            if r.status_code == 200 and body.get("rt_cd") == "0":
                return body, dict(r.headers)
            # 초당 호출 초과(EGW00201) 또는 5xx 는 잠시 후 재시도. 주문(POST)은 중복 위험이 있어 재시도 안 함.
            retryable = code == "EGW00201" or r.status_code >= 500
            if code == "EGW00123":  # 토큰 만료
                self._token = None
                self._token_file.unlink(missing_ok=True)
                retryable = True
            if retryable and method == "GET" and attempt < retries:
                time.sleep(1 + attempt)
                continue
            raise KisError(f"{tr_id} 실패 [{code}] {body.get('msg1', r.text[:200])}", code)
        raise KisError(f"{tr_id} 재시도 초과")

    # ---------- 시세 ----------
    def quote(self, code: str) -> Quote:
        body, _ = self._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100",
                             {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
        o = body.get("output", {})
        status_known = all(o.get(f) not in (None, "") for f in STATUS_FIELDS)
        tradable = (status_known
                    and o.get("iscd_stat_cls_code") not in BAD_STAT_CODES
                    and o.get("mrkt_warn_cls_code") not in BAD_WARN_CODES
                    and o.get("temp_stop_yn") != "Y"
                    and o.get("short_over_yn", "N") != "Y"     # 단기과열
                    and o.get("sltr_yn", "N") != "Y")          # 정리매매
        vi = o.get("vi_cls_code", "N") not in ("N", "", "0")
        return Quote(code=code, name=o.get("hts_kor_isnm", code) or code,
                     price=_num(o.get("stck_prpr")), open=_num(o.get("stck_oprc")),
                     high=_num(o.get("stck_hgpr")), low=_num(o.get("stck_lwpr")),
                     amount=_num(o.get("acml_tr_pbmn")), marcap=_num(o.get("hts_avls")) * 1e8,
                     tradable=tradable, vi=vi)

    def daily_history(self, code: str, end: datetime, days: int = 60) -> tuple[list[str], DailyHistory]:
        """end 이전 날짜까지의 일봉(수정주가). 날짜 목록과 DailyHistory 를 돌려준다 (오래된 순)."""
        start = end - timedelta(days=days)
        body, _ = self._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
                             "FHKST03010100", {
                                 "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code,
                                 "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                                 "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
                                 "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
        rows = [r for r in body.get("output2", []) if r.get("stck_bsop_date")]
        cutoff = end.strftime("%Y%m%d")
        rows = sorted((r for r in rows if r["stck_bsop_date"] < cutoff), key=lambda r: r["stck_bsop_date"])
        return ([r["stck_bsop_date"] for r in rows],
                DailyHistory(closes=[_num(r["stck_clpr"]) for r in rows],
                             amounts=[_num(r["acml_tr_pbmn"]) for r in rows],
                             highs=[_num(r["stck_hgpr"]) for r in rows]))

    def index_closes(self, index_code: str, end: datetime, days: int = 45) -> list[float]:
        """업종지수 일별 종가 (0001 코스피, 1001 코스닥). 오늘 진행 중인 값이 있으면 마지막에 포함된다."""
        start = end - timedelta(days=days)
        body, _ = self._call("GET", "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice",
                             "FHKUP03500100", {
                                 "FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": index_code,
                                 "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                                 "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"})
        rows = sorted((r for r in body.get("output2", []) if r.get("stck_bsop_date")),
                      key=lambda r: r["stck_bsop_date"])
        return [_num(r["bstp_nmix_prpr"]) for r in rows]

    # ---------- 계좌 ----------
    def _acct(self) -> dict:
        return {"CANO": self.cfg.cano, "ACNT_PRDT_CD": self.cfg.acnt_prdt_cd}

    def balance(self) -> tuple[dict[str, dict], dict]:
        """(보유종목 {code: {qty, avg, price, name}}, 요약 output2)."""
        holdings: dict[str, dict] = {}
        fk = nk = ""
        tr_cont = ""
        summary: dict = {}
        for _ in range(10):
            body, headers = self._call("GET", "/uapi/domestic-stock/v1/trading/inquire-balance",
                                       self._tr("VTTC8434R", "TTTC8434R"), {
                                           **self._acct(), "AFHR_FLPR_YN": "N", "OFL_YN": "", "INQR_DVSN": "02",
                                           "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N",
                                           "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00",
                                           "CTX_AREA_FK100": fk, "CTX_AREA_NK100": nk}, tr_cont=tr_cont)
            for r in body.get("output1", []):
                q = int(_num(r.get("hldg_qty")))
                if q > 0:
                    holdings[r["pdno"]] = dict(qty=q, avg=_num(r.get("pchs_avg_pric")),
                                               price=_num(r.get("prpr")), name=r.get("prdt_name", ""))
            out2 = body.get("output2", [])
            summary = out2[0] if isinstance(out2, list) and out2 else (out2 or {})
            if headers.get("tr_cont") in ("F", "M"):
                fk, nk, tr_cont = body.get("ctx_area_fk100", ""), body.get("ctx_area_nk100", ""), "N"
            else:
                break
        return holdings, summary

    def buyable_cash(self, code: str) -> float:
        """미수 없이 살 수 있는 금액 (레버리지 금지, D-005)."""
        body, _ = self._call("GET", "/uapi/domestic-stock/v1/trading/inquire-psbl-order",
                             self._tr("VTTC8908R", "TTTC8908R"), {
                                 **self._acct(), "PDNO": code, "ORD_UNPR": "", "ORD_DVSN": "01",
                                 "CMA_EVLU_AMT_ICLD_YN": "N", "OVRS_ICLD_YN": "N"})
        return _num(body.get("output", {}).get("nrcvb_buy_amt"))

    # ---------- 주문 ----------
    def order_market(self, side: str, code: str, qty: int) -> str:
        """시장가 주문. 주문번호를 돌려준다. side: 'buy' | 'sell'."""
        if qty <= 0:
            raise ValueError("수량은 1 이상")
        if side == "buy":
            tr = self._tr("VTTC0012U", "TTTC0012U")
        elif side == "sell":
            tr = self._tr("VTTC0011U", "TTTC0011U")
        else:
            raise ValueError(side)
        params = {**self._acct(), "PDNO": code, "ORD_DVSN": "01", "ORD_QTY": str(int(qty)), "ORD_UNPR": "0",
                  "EXCG_ID_DVSN_CD": "KRX"}
        if side == "sell":
            params["SLL_TYPE"] = "01"
        body, _ = self._call("POST", "/uapi/domestic-stock/v1/trading/order-cash", tr, params, retries=0)
        return body.get("output", {}).get("ODNO", "")

    def fill_of(self, order_no: str, code: str, day: datetime) -> tuple[int, float]:
        """(체결수량, 평균체결가). 체결 전이면 (0, 0)."""
        d = day.strftime("%Y%m%d")
        body, _ = self._call("GET", "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
                             self._tr("VTTC0081R", "TTTC0081R"), {
                                 **self._acct(), "INQR_STRT_DT": d, "INQR_END_DT": d, "SLL_BUY_DVSN_CD": "00",
                                 "PDNO": code, "CCLD_DVSN": "00", "INQR_DVSN": "00", "INQR_DVSN_3": "00",
                                 "ORD_GNO_BRNO": "", "ODNO": order_no, "INQR_DVSN_1": "",
                                 "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""})
        for r in body.get("output1", []):
            if r.get("odno", "").lstrip("0") == order_no.lstrip("0"):
                return int(_num(r.get("tot_ccld_qty"))), _num(r.get("avg_prvs"))
        return 0, 0.0
