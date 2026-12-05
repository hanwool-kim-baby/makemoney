"""텔레그램 알림. 토큰·채팅 ID 가 없으면 로그만 남긴다. 알림 실패가 매매를 멈추게 하지 않는다."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, token: str = "", chat_id: str = "", prefix: str = ""):
        self.token, self.chat_id, self.prefix = token, chat_id, prefix
        self.sent: list[str] = []   # 테스트·점검용

    def send(self, text: str) -> None:
        msg = f"{self.prefix}{text}"
        self.sent.append(msg)
        log.info("알림: %s", msg.replace("\n", " | "))
        if not (self.token and self.chat_id):
            return
        try:
            requests.post(f"https://api.telegram.org/bot{self.token}/sendMessage",
                          data={"chat_id": self.chat_id, "text": msg[:4000]}, timeout=10)
        except requests.RequestException as e:
            log.warning("텔레그램 전송 실패: %s", e)
