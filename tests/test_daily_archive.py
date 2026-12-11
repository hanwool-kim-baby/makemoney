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


def test_parse_master_ignores_control_chars():
    tail = 222
    line = "005930".ljust(9) + "KR7005930003" + "삼성전자" + "ST" + "0" * 10 + "\x1c" + "0" * (tail - 14) + "\n"
    rows = parse_master(line.encode("cp949"), tail)
    assert len(rows) == 1 and rows[0]["code"] == "005930" and rows[0]["group"] == "ST"


class FakeNewsNoCont:
    """연속조회 표시 없이 시각을 앞당겨 다시 요청해야 하는 경우."""
    def __init__(self):
        self.hours = []

    def _call(self, method, path, tr_id, params, tr_cont=""):
        h = params["FID_INPUT_HOUR_1"]
        self.hours.append(h)
        if h == "0000235959":
            rows = [("153000", "3"), ("120000", "2")]
        elif h == "0000120000":
            rows = [("120000", "2"), ("090000", "1"), ("080000", "0")]
        else:
            rows = [("090000", "1")]
        return {"output1": [{"data_dt": "20261207", "data_tm": t, "hts_pbnt_titl_cntt": s,
                             "cntt_usiq_srno": s} for t, s in rows]}, {}


def test_fetch_news_time_fallback():
    k = FakeNewsNoCont()
    news = fetch_news(k, "005930", "20261207")
    assert [n["serial"] for n in news] == ["0", "1", "2", "3"]
    assert k.hours[:2] == ["0000235959", "0000120000"]


def test_merge_bars():
    from daytrade.daily_archive import merge_bars
    old = [{"time": "090000", "close": "1"}, {"time": "090100", "close": "2"}]
    new = [{"time": "090100", "close": "3"}, {"time": "153000", "close": "4"}]
    m = merge_bars(old, new)
    assert [b["time"] for b in m] == ["090000", "090100", "153000"] and m[1]["close"] == "3"


def test_merge_bars_drops_summary_rows():
    from daytrade.daily_archive import merge_bars
    m = merge_bars([{"time": "153000"}, {"time": "888888"}, {"time": "999999"}], [])
    assert [b["time"] for b in m] == ["153000"]
