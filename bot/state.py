"""봇 상태 저장 (JSON 파일). 재시작해도 포지션·손절가·한도 계산이 이어지도록 한다."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path


def new_state(capital: float) -> dict:
    return {
        "cash": capital,              # 봇 장부상 현금 (BOT_CAPITAL 에서 시작, 복리)
        "positions": {},              # code -> 포지션 dict
        "peak": capital,              # 최고 평가금 (MDD 계산)
        "month": "",                  # "YYYY-MM"
        "month_start_equity": capital,
        "prev_close_equity": capital,
        "halted": False,              # MDD·월 한도 도달 시 True. 사용자가 resume 해야 풀림
        "halt_reason": "",
        "blocked_date": "",           # 이 날짜에는 신규 매수 금지 (하루 한도·API 오류)
        "blocked_reason": "",
        "done": {},                   # 단계별 마지막 실행 날짜
        "universe": [], "universe_date": "",
        "candidates": [],
    }


class StateStore:
    def __init__(self, data_dir: Path, capital: float):
        self.dir = data_dir
        self.path = data_dir / "state.json"
        self.trades_path = data_dir / "trades.csv"
        self.capital = capital

    def load(self) -> dict:
        if self.path.exists():
            s = json.loads(self.path.read_text(encoding="utf-8"))
            base = new_state(self.capital)
            base.update(s)
            return base
        return new_state(self.capital)

    def save(self, s: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)  # 중간에 꺼져도 파일이 깨지지 않게

    def append_trade(self, row: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        new = not self.trades_path.exists()
        with self.trades_path.open("a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["time", "code", "name", "side", "qty", "price", "reason", "pnl",
                                              "order_no", "dry_run"])
            if new:
                w.writeheader()
            w.writerow({k: row.get(k, "") for k in w.fieldnames})
