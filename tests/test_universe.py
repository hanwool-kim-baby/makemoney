from datetime import date, timedelta

from bot.universe import build_universe, static_ok

HEAD = "Code,Name,Market,Dept,Close,Amount,Marcap\n"


def test_universe_from_cached_snapshots(tmp_path):
    rows = ["005930,삼성전자,KOSPI,,70000,500000000000,400000000000000",
            "000105,우선주,KOSPI,,70000,500000000000,400000000000000",
            "123450,작은회사,KOSDAQ,,5000,20000000000,50000000000",
            "222220,관리회사,KOSDAQ,관리종목(소속부없음),5000,50000000000,500000000000",
            "333330,거래적음,KOSDAQ,,5000,5000000000,500000000000"]
    d = date(2026, 12, 7)
    n = 0
    while n < 20:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            (tmp_path / f"{d.isoformat()}.csv").write_text(HEAD + "\n".join(rows), encoding="utf-8")
            n += 1
    u = build_universe(date(2026, 12, 7), tmp_path, http=object())
    assert [x["code"] for x in u] == ["005930"]


def test_static_filter():
    assert not static_ok(dict(Code="123450", Name="OO스팩1호", Market="KOSDAQ", Dept=""))
    assert not static_ok(dict(Code="123450", Name="A", Market="KONEX", Dept=""))
    assert static_ok(dict(Code="123450", Name="A", Market="KOSDAQ", Dept="우량기업부"))
