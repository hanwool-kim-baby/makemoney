"""KIS 클라이언트를 가짜 HTTP 로 점검 (실제 서버 호출 없음)."""
import json

import pytest

from bot import config as cf
from bot import kis as kmod
from bot.kis import KisClient, KisError


class Resp:
    def __init__(self, body, status=200, headers=None):
        self.status_code, self._b, self.headers = status, body, headers or {}
        self.content = json.dumps(body).encode()
        self.text = self.content.decode()

    def json(self):
        return self._b


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _hit(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.routes[url.split("29443")[1]]
        return r.pop(0) if isinstance(r, list) else r

    def get(self, url, **kw):
        return self._hit("GET", url, **kw)

    def post(self, url, **kw):
        return self._hit("POST", url, **kw)


@pytest.fixture
def cfg(tmp_path):
    return cf.Config(env="paper", base_url=cf.PAPER_URL, app_key="k", app_secret="s", cano="12345678",
                     acnt_prdt_cd="01", capital=1e6, data_dir=tmp_path, telegram_token="", telegram_chat_id="",
                     dry_run=False)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(kmod.time, "sleep", lambda s: None)


TOKEN = Resp({"access_token": "T", "expires_in": 86400})


def test_quote_parsing_and_headers(cfg):
    http = FakeHttp({"/oauth2/tokenP": TOKEN, "/uapi/domestic-stock/v1/quotations/inquire-price": Resp(
        {"rt_cd": "0", "output": {"hts_kor_isnm": "삼성전자", "stck_prpr": "70000", "stck_oprc": "69000",
                                  "stck_hgpr": "71000", "stck_lwpr": "68000", "acml_tr_pbmn": "5000000000",
                                  "hts_avls": "4000000", "iscd_stat_cls_code": "55", "mrkt_warn_cls_code": "00",
                                  "temp_stop_yn": "N", "vi_cls_code": "N"}})})
    k = KisClient(cfg, session=http)
    q = k.quote("005930")
    assert q.price == 70000 and q.marcap == 4000000e8 and q.tradable and not q.vi
    hdr = http.calls[-1][2]["headers"]
    assert hdr["tr_id"] == "FHKST01010100" and hdr["authorization"] == "Bearer T"
    # 토큰은 파일에 저장되어 재사용된다
    k2 = KisClient(cfg, session=FakeHttp({}))
    assert k2.token() == "T"


def test_warning_stock_not_tradable(cfg):
    http = FakeHttp({"/oauth2/tokenP": TOKEN, "/uapi/domestic-stock/v1/quotations/inquire-price": Resp(
        {"rt_cd": "0", "output": {"stck_prpr": "1000", "mrkt_warn_cls_code": "02"}})})
    assert not KisClient(cfg, session=http).quote("000100").tradable


def test_order_uses_paper_tr_and_is_not_retried(cfg):
    http = FakeHttp({"/oauth2/tokenP": TOKEN, "/uapi/domestic-stock/v1/trading/order-cash": [
        Resp({"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수 초과"}, status=500),
        Resp({"rt_cd": "0", "output": {"ODNO": "1"}})]})
    k = KisClient(cfg, session=http)
    with pytest.raises(KisError):
        k.order_market("buy", "005930", 1)
    orders = [c for c in http.calls if c[1].endswith("order-cash")]
    assert len(orders) == 1
    assert orders[0][2]["headers"]["tr_id"] == "VTTC0012U"
    body = json.loads(orders[0][2]["data"])
    assert body["ORD_DVSN"] == "01" and body["CANO"] == "12345678"


def test_get_retries_on_rate_limit(cfg):
    http = FakeHttp({"/oauth2/tokenP": TOKEN, "/uapi/domestic-stock/v1/quotations/inquire-price": [
        Resp({"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당"}, status=500),
        Resp({"rt_cd": "0", "output": {"stck_prpr": "1000"}})]})
    assert KisClient(cfg, session=http).quote("000100").price == 1000


@pytest.mark.parametrize("extra", [
    {"short_over_yn": "Y"}, {"sltr_yn": "Y"}, {"iscd_stat_cls_code": "59"}, {"temp_stop_yn": "Y"},
    {"vi_cls_code": None},   # 상태를 못 받으면 차단 (D-035)
])
def test_status_blocks(cfg, extra):
    o = {"stck_prpr": "1000", "iscd_stat_cls_code": "55", "mrkt_warn_cls_code": "00", "temp_stop_yn": "N",
         "vi_cls_code": "N"}
    o.update(extra)
    o = {k: v for k, v in o.items() if v is not None}
    http = FakeHttp({"/oauth2/tokenP": TOKEN, "/uapi/domestic-stock/v1/quotations/inquire-price": Resp(
        {"rt_cd": "0", "output": o})})
    assert not KisClient(cfg, session=http).quote("000100").tradable
