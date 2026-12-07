from daytrade.daily_archive import (fetch_index_minutes, fetch_news, in_universe, is_common_stock,
                                    parse_master)


def _mst_line(code, name, group, tail):
    head = code.ljust(9) + "KR7000000000"[:12] + name
    return head + group + "0" * (tail - 3) + "\n"


def test_parse_master_and_filter():
    tail = 222
    raw = "".join([_mst_line("005930", "삼성전자", "ST", tail), _mst_line("005935", "삼성전자우", "ST", tail),
                   _mst_line("069500", "KODEX 200", "EF", tail), _mst_line("123450", "하나스팩10호", "ST", tail)])
    rows = parse_master(raw.encode("cp949"), tail)
    assert [r["code"] for r in rows] == ["005930", "005935", "069500", "123450"]
    assert rows[0]["name"] == "삼성전자" and rows[0]["group"] == "ST"
    assert [r["code"] for r in rows if is_common_stock(r)] == ["005930"]


def test_in_universe():
    assert in_universe({"prev_close": "10000", "high": "10400"})
    assert not in_universe({"prev_close": "10000", "high": "10399"})
    assert not in_universe({"prev_close": "900", "high": "2000"})
    assert not in_universe({"prev_close": "300001", "high": "400000"})
    assert not in_universe({"prev_close": "", "high": "1"})


class FakeNews:
    """뉴스: 2쪽, 둘째 쪽에 전날 제목이 섞여 있음."""
    def __init__(self):
        self.calls = []

    def _call(self, method, path, tr_id, params, tr_cont=""):
        self.calls.append((params["FID_INPUT_DATE_1"], tr_cont))
        if not tr_cont:
            return {"output": [{"data_dt": "20261207", "data_tm": "153000", "hts_pbnt_titl_cntt": "B",
                                "cntt_usiq_srno": "2", "dorg": "공시", "iscd1": "005930"},
                               {"data_dt": "20261207", "data_tm": "090100", "hts_pbnt_titl_cntt": "A",
                                "cntt_usiq_srno": "1", "dorg": "뉴스"}]}, {"tr_cont": "M"}
        return {"output": [{"data_dt": "20261207", "data_tm": "090100", "hts_pbnt_titl_cntt": "A",
                            "cntt_usiq_srno": "1"},
                           {"data_dt": "20261206", "data_tm": "180000", "hts_pbnt_titl_cntt": "old",
                            "cntt_usiq_srno": "0"}]}, {"tr_cont": "M"}


def test_fetch_news_one_day_sorted_dedup():
    k = FakeNews()
    news = fetch_news(k, "005930", "20261207")
    assert [n["title"] for n in news] == ["A", "B"]
    assert news[1]["codes"] == "005930"
    assert k.calls[0][0] == "0020261207" and len(k.calls) == 2


class FakeIndex:
    def __init__(self):
        self.n = 0

    def _call(self, method, path, tr_id, params, tr_cont=""):
        self.n += 1
        times = ["153000", "152000"] if self.n == 1 else ["090100", "090000"]
        return {"output2": [{"stck_bsop_date": "20261207", "stck_cntg_hour": t, "bstp_nmix_prpr": "700"}
                            for t in times]}, {"Tr_cont": "M" if self.n == 1 else "D"}


def test_fetch_index_minutes_pages():
    bars = fetch_index_minutes(FakeIndex(), "1001", "20261207")
    assert [b["time"] for b in bars] == ["090000", "090100", "152000", "153000"]
