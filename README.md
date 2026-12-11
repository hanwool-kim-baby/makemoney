# makemoney — 한국주식 수급주 스윙 자동매매 봇 (모의투자)

한국투자증권 KIS Open API 로 **모의투자 계좌**에서 매매하는 봇입니다.
매매기준은 프로젝트 기준 문서(`trading-project/docs/`, 00 매매원칙 → 02 매매기준)를 그대로 옮겼고,
같은 규칙을 `backtest/` 의 백테스트 코드와 비교 검증합니다.

> ⚠️ **실전투자는 막혀 있습니다.** 봇이 스스로 실전으로 바꾸는 코드는 없습니다.
> 실전 전환은 사용자가 직접 결정하고, 서버 설정을 직접 바꿔야만 열립니다 (D-026).

## 무엇을 하나요

| 시각 (한국시간) | 하는 일 |
|---|---|
| 08:00 | 종목 유니버스 갱신(시총 1,000억↑, 20일 평균 거래대금 50억↑, 1,000원~30만원, 관리·스팩·우선주 제외), 일봉 준비, 계좌 대조 |
| 09:00 | 갭하락으로 손절가 아래에서 시작한 종목 전량 정리 |
| 09:01~15:10 | 30초마다 보유 종목 점검: 손절 → 불타기(다음 날 전일 고가 돌파 시 나머지 50%) → 1차 익절(+10%에 절반, 체결 후 남은 물량 손절가를 본전으로, D-076) |
| 14:50 | 유니버스 전체 현재가 조회, 매수 후보 추리기 |
| 15:12 | 보유 종목 마감 판단(20일선 이탈 전량, 5일선 첫 이탈 절반, 5일선 아래 2일 연속 전량) → 계좌 한도 점검 → 신규 매수 50% (해당 시장 지수가 20일선 아래면 매수 안 함, 시장가) |
| 15:40 | 잔고 대조, 텔레그램 일일 보고 |

매수 신호(02 문서 3절): 거래대금 ≥ 20일 평균 ×2, 20일선 상승 중, 시가는 5·20일선 아래·현재가는 두 선 위, 강한 마감(당일 범위 상단 20%), 과열 제외(20일선 +20% 이내).
수량: 손절 시 계좌 손실 3%가 되도록 역산(D-030), 손절폭 3~6%(D-043), 종목당 1/5 상한, 최대 5종목(D-048), 첫 진입 항상 50%.

안전장치
- 하루 -5% → 그날 신규 매수 중단 / 월 -10%·최고점 대비 -20% → **봇 정지** (신규 매수 멈춤, 보유 종목 손절·청산은 계속). 점검 후 `python -m bot resume` 으로 재개.
- API·주문 오류 → 그날 신규 매수 중단 + 알림 (D-020)
- 미수 없이 살 수 있는 금액만 주문 (레버리지 금지, D-005)
- 진입 전 안전 점검(D-035): 투자경고·위험·단기과열·정리매매·VI·거래정지 종목 차단(상태를 못 받아도 차단), 현재가 ≤ 손절가면 차단, 왕복 수수료+세금+예상 밀림이 주당 위험의 30%를 넘으면 차단
- 보유 종목도 VI·거래정지 중에는 주문 보류, 해제 후 규칙대로 판단
- 봇은 `BOT_CAPITAL`(기본 100만원)만 운용하고 수익은 복리로 이어 갑니다. 모의계좌 잔고가 더 커도 그 이상 쓰지 않습니다.

## 폴더

```
bot/            봇 코드
  strategy.py   매매기준 (순수 함수, 숫자는 모두 초기값)
  kis.py        KIS REST 클라이언트 (모의/실전 TR 구분, 호출 속도 제한, 재시도)
  engine.py     하루 매매 흐름
  universe.py   종목 유니버스
  config.py     설정·실전 차단
  main.py       실행 진입점 (python -m bot ...)
backtest/       백테스트 코드와 결과 (기존 프로젝트 파일에서 옮김)
tests/          테스트 (실제 API 호출 없음)
deploy/         서버용 systemd 서비스 예시
```

## 처음 설정하기

### 1. 비밀값 넣기 (채팅·코드에 붙여넣지 마세요)

```bash
git clone https://github.com/hanwool-kim-baby/makemoney.git
cd makemoney
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
nano .env        # KIS_APP_KEY, KIS_APP_SECRET, KIS_ACCOUNT_NO(모의계좌), 텔레그램 값 입력
```

`.env` 는 `.gitignore` 에 들어 있어 GitHub 에 올라가지 않습니다.

### 2. 연결 점검 (주문 없음)

```bash
python -m bot check            # 토큰·잔고·시세 조회 확인
python -m bot check telegram   # 텔레그램 테스트 메시지
```

### 3. 실행

`python -m bot run` 을 켜 두면 시간표대로 모의투자 주문이 나갑니다 (사용자 결정: 점검 모드 없이 첫날부터 모의 주문).
주문 없이 알림만 보고 싶을 때는 `.env` 에 `BOT_DRY_RUN=1` 을 넣으면 됩니다.

### 4. 서버에서 계속 실행

리눅스 클라우드 서버(월 1만원 안팎)에 위 1~3단계를 한 뒤:

```bash
sudo cp deploy/makemoney-bot.service /etc/systemd/system/   # 파일 안의 사용자·경로를 서버에 맞게 수정
sudo systemctl daemon-reload && sudo systemctl enable --now makemoney-bot
journalctl -u makemoney-bot -f    # 로그 보기 (data/bot.log 에도 저장)
```

서버 시간대와 관계없이 봇은 한국시간으로 동작합니다. 휴장일은 `exchange_calendars` 로 판단합니다(달력은 1년 단위로 갱신되니 매년 `pip install -U exchange_calendars`).

### 텔레그램 봇 만들기

1. 텔레그램에서 `@BotFather` → `/newbot` → 받은 토큰을 `.env` 의 `TELEGRAM_BOT_TOKEN` 에
2. 만든 봇에게 아무 메시지나 보낸 뒤, 브라우저에서 `https://api.telegram.org/bot<토큰>/getUpdates` 를 열어 `"chat":{"id":...}` 숫자를 `TELEGRAM_CHAT_ID` 에

## 명령

```bash
python -m bot run              # 시간표대로 계속 실행
python -m bot status           # 장부 상태
python -m bot once report      # 한 단계만 실행 (premarket|open|monitor|scan|close|report)
python -m bot resume           # 정지된 봇 재개 (점검 후 사용자가 직접)
python -m pytest -q            # 테스트
```

## 백테스트와 다른 점 (알고 쓰기)

- 백테스트는 종가로 판단·체결하지만, 봇은 **15:12 현재가**로 판단하고 시장가로 삽니다. 거래대금은 마감 전 값이라 조금 보수적입니다.
- 장중 손절·익절은 30초 간격 점검이라 실제 체결가가 손절가보다 불리할 수 있습니다.
- 수수료·세금은 장부에 초기값(수수료 0.015%, 세금 0.20%)으로 반영합니다. 모의투자의 실제 비용과 다를 수 있습니다.
- `tests/test_strategy.py` 가 같은 데이터에서 봇과 백테스트의 매수 신호가 일치하는지, 매매기준 숫자가 같은지 검사합니다.

## 매매기준 바꾸기

숫자는 모두 초기값입니다(D-014). 바꿀 때는 `bot/strategy.py` 의 `PARAMS` 와 `backtest/backtest_swing.py` 의 `CFG` 를 같이 바꾸고, 기준 문서의 `decisions.md` 에 기록하세요.

## 매일 장 마감 자료 쌓기 (daytrade/daily_archive.py)

급등주 무릎매매 K15(공시 거르기)·K16(재료 확인) 검증용. 조회만 하고 주문은 없음.

- 한 번 실행: `python -m daytrade.daily_archive --env-file .env.collect`
- 과거 뉴스 시험: `python -m daytrade.daily_archive --env-file .env.collect --news-probe 20251201 005930`
- 자동 실행 등록 (평일 16:00, 꺼져 있었으면 켜진 뒤 실행): `powershell -ExecutionPolicy Bypass -File deploy\register_daily_archive.ps1`
- 지수 1분봉은 한 번에 약 100분치만 받아지므로 장중 추가 실행 등록 (평일 10:40·12:20·14:00): `powershell -ExecutionPolicy Bypass -File deploy\register_index_intraday.ps1`
- 장중(08:00~15:40)에는 실행하지 않고, 지수 1분봉이 없는 날은 휴장일로 보고 끝냄. 기록: `logs\daily_archive.log`
- 저장: `data/archive/YYYYMMDD/` (snapshot.csv, targets.csv, news.csv, index_0001.csv, index_1001.csv, master/), 1분봉은 `data/minutes/YYYYMMDD/`
