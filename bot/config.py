"""설정 읽기. 비밀값(앱키·시크릿·계좌번호·텔레그램 토큰)은 코드에 넣지 않고 환경변수 / .env 에서만 읽는다.

실전 차단:
  - 기본은 모의투자(KIS_ENV=paper). 실전 도메인은 아래 두 값이 **모두** 정확할 때만 열린다.
      KIS_ENV=real
      KIS_REAL_CONFIRM=I_ACCEPT_REAL_MONEY_RISK
  - 봇 코드 어디에도 실전으로 바꾸는 코드는 없다. 실전 전환은 사용자가 서버 설정을 직접 바꿔야 한다 (D-026).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PAPER_URL = "https://openapivts.koreainvestment.com:29443"
REAL_URL = "https://openapi.koreainvestment.com:9443"
REAL_CONFIRM_PHRASE = "I_ACCEPT_REAL_MONEY_RISK"


class ConfigError(RuntimeError):
    pass


def load_dotenv(path: Path) -> None:
    """아주 단순한 .env 로더 (이미 설정된 환경변수는 덮어쓰지 않음)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Config:
    env: str                 # "paper" | "real"
    base_url: str
    app_key: str
    app_secret: str
    cano: str                # 계좌번호 앞 8자리
    acnt_prdt_cd: str        # 계좌번호 뒤 2자리
    capital: float           # 봇이 운용하는 금액 (모의계좌 잔고가 더 커도 이 금액만 씀)
    data_dir: Path
    telegram_token: str
    telegram_chat_id: str
    dry_run: bool            # True 면 주문을 보내지 않고 로그·알림만

    @property
    def is_paper(self) -> bool:
        return self.env == "paper"

    @property
    def rate_per_sec(self) -> float:
        # KIS 권장: 모의 초당 2건, 실전 초당 20건. 여유를 두고 조금 낮춘다.
        return 1.8 if self.is_paper else 15.0


def resolve_env(env: str, confirm: str) -> tuple[str, str]:
    env = (env or "paper").strip().lower()
    if env in ("paper", "demo", "vps", "mock"):
        return "paper", PAPER_URL
    if env == "real":
        if confirm != REAL_CONFIRM_PHRASE:
            raise ConfigError(
                "실전투자는 막혀 있습니다. KIS_ENV=real 과 KIS_REAL_CONFIRM 을 사용자가 직접 설정해야 합니다."
            )
        return "real", REAL_URL
    raise ConfigError(f"알 수 없는 KIS_ENV 값: {env!r} (paper 또는 real)")


def load_config(env_file: str | None = ".env", require_keys: bool = True) -> Config:
    if env_file:
        load_dotenv(Path(env_file))
    env, url = resolve_env(os.environ.get("KIS_ENV", "paper"), os.environ.get("KIS_REAL_CONFIRM", ""))
    acct = os.environ.get("KIS_ACCOUNT_NO", "").replace("-", "").strip()
    app_key = os.environ.get("KIS_APP_KEY", "").strip()
    app_secret = os.environ.get("KIS_APP_SECRET", "").strip()
    if require_keys:
        missing = [n for n, v in (("KIS_APP_KEY", app_key), ("KIS_APP_SECRET", app_secret),
                                  ("KIS_ACCOUNT_NO", acct)) if not v]
        if missing:
            raise ConfigError(f".env 에 값이 없습니다: {', '.join(missing)}")
        if len(acct) != 10 or not acct.isdigit():
            raise ConfigError("KIS_ACCOUNT_NO 는 '12345678-01' 형식(숫자 10자리)이어야 합니다.")
    return Config(
        env=env, base_url=url, app_key=app_key, app_secret=app_secret,
        cano=acct[:8], acnt_prdt_cd=acct[8:10] or "01",
        capital=float(os.environ.get("BOT_CAPITAL", "1000000")),
        data_dir=Path(os.environ.get("BOT_DATA_DIR", "data")),
        telegram_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
        dry_run=os.environ.get("BOT_DRY_RUN", "0").strip() in ("1", "true", "yes"),
    )
