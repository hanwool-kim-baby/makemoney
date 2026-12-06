from daytrade.collect_minutes import fetch_day


class FakeKis:
    """KIS 일별분봉: 입력 시각 이하 최근 120개를 최신순으로 돌려줌."""
    def __init__(self, date):
        self.date, self.calls = date, 0
        mins = []
        h, m = 9, 0
        while (h, m) <= (15, 30):
            if not (h == 15 and 20 <= m < 30):
                mins.append(f"{h:02d}{m:02d}00")
            m += 1
            if m == 60:
                h, m = h + 1, 0
        self.mins = mins

    def _call(self, method, path, tr_id, params):
        self.calls += 1
        hour = params["FID_INPUT_HOUR_1"]
        sel = [t for t in self.mins if t <= hour][-120:][::-1]
        return {"output2": [{"stck_bsop_date": self.date, "stck_cntg_hour": t, "stck_oprc": "1",
                             "stck_hgpr": "1", "stck_lwpr": "1", "stck_prpr": "1", "cntg_vol": "1",
                             "acml_tr_pbmn": "1"} for t in sel]}, {}


def test_fetch_day_pages_full_session():
    k = FakeKis("20261204")
    bars = fetch_day(k, "005930", "20261204")
    assert len(bars) == len(k.mins)
    assert bars[0]["time"] == "090000" and bars[-1]["time"] == "153000"
    assert k.calls <= 5


def test_collect_window_avoids_swing_bot_hours():
    from datetime import datetime
    from daytrade.collect_minutes import allowed
    assert not allowed(datetime(2026, 12, 7, 7, 30))   # 월 07:30 금지
    assert not allowed(datetime(2026, 12, 7, 15, 59))
    assert allowed(datetime(2026, 12, 7, 16, 0))
    assert allowed(datetime(2026, 12, 8, 7, 29))
    assert allowed(datetime(2026, 12, 12, 11, 0))      # 토요일
