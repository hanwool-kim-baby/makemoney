import csv
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "creon"))
import creon_minutes as cm  # noqa: E402


class FakeChart:
    """크레온 StockChart 흉내: 최신 → 과거 순으로 한 번에 `batch`개씩 준다."""

    def __init__(self, rows, batch=1000, fail_first=0):
        self.all = sorted(rows, reverse=True)
        self.batch, self.pos, self.fail_left = batch, 0, fail_first
        self.cur, self.inputs = [], {}

    def SetInputValue(self, k, v):
        self.inputs[k] = v

    def BlockRequest(self):
        if self.fail_left:
            self.fail_left -= 1
            self._status = 1
            return
        self._status = 0
        self.cur = self.all[self.pos:self.pos + self.batch]
        self.pos += len(self.cur)

    def GetDibStatus(self):
        return self._status

    def GetDibMsg1(self):
        return "busy"

    def GetHeaderValue(self, i):
        assert i == 3
        return len(self.cur)

    def GetDataValue(self, col, i):
        return self.cur[i][col]

    @property
    def Continue(self):
        return 1 if self.pos < len(self.all) else 0


def make_rows(days=3):
    rows = []
    for d in range(days):
        date = 20250102 + d
        for t in [901, 902, 959, 1000, 1520, 1530]:
            rows.append((date, t, 100, 101, 99, 100, 10, 1000))
    return rows


def test_start_time_conversion():
    assert cm.creon_to_start_time(901) == "090000"
    assert cm.creon_to_start_time(1000) == "095900"
    assert cm.creon_to_start_time(1520) == "151900"
    assert cm.creon_to_start_time(1530) == "153000"


def test_fetch_all_pages_and_sorts_oldest_first():
    rows = make_rows(3)
    ch = FakeChart(rows, batch=4)
    waits = []
    out, req = cm.fetch_all_minutes(ch, lambda: waits.append(1), "A005930", log=lambda *_: None)
    assert out == sorted(rows)
    assert req == 5 and len(waits) == 5          # 18행 / 4 = 5번
    assert ch.inputs[9] == ord("0")               # 기본은 실제 가격
    assert ch.inputs[6] == ord("m") and ch.inputs[7] == 1


def test_fetch_retries_on_status_error(monkeypatch):
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)
    ch = FakeChart(make_rows(1), batch=100, fail_first=2)
    out, req = cm.fetch_all_minutes(ch, lambda: None, "A005930", log=lambda *_: None)
    assert len(out) == 6 and req == 3


def test_export_days_matches_kis_layout(tmp_path):
    src = tmp_path / "src"
    cm.write_gz_csv(src / "A005930.csv.gz", sorted(make_rows(2)))
    lst = tmp_path / "list.csv"
    lst.write_text("Date,Code\n2025-01-03,005930\n20250110,005930\n", encoding="utf-8")
    n = cm.export_days(src, lst, tmp_path / "out", log=lambda *_: None)
    assert n == 1
    with open(tmp_path / "out" / "20250103" / "005930.csv", encoding="utf-8") as f:
        rs = list(csv.DictReader(f))
    assert [r["time"] for r in rs] == ["090000", "090100", "095800", "095900", "151900", "153000"]
    assert list(rs[0].keys()) == cm.EXPORT_COLUMNS


def test_gz_roundtrip(tmp_path):
    p = tmp_path / "x.csv.gz"
    cm.write_gz_csv(p, [(20250102, 901, 1, 2, 0, 1, 5, 50)])
    with gzip.open(p, "rt", encoding="utf-8") as f:
        assert f.read().splitlines()[0] == ",".join(cm.COLUMNS)
