@echo off
rem 1분봉 수집: 장중 고가 +4% 이상 종목 + 래리 윌리엄스 돌파 목록 (1년치, 오래된 날부터, 이어받기)
rem  - 실전 키(.env.collect): 조회 전용, 하루 종일
rem  - 모의 키(.env): 스윙 봇과 같은 키라 평일 07:30~16:00 에는 쉼
rem 창을 닫으면 멈추고, 다시 실행하면 이어서 받습니다.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d D:\workspace\makemoney
:again
.venv\Scripts\python -u -m daytrade.collect_minutes --env-file .env.collect --rate 1.3 --paper-too --oldest-first --days 400 --list daytrade/surge_list.csv,daytrade/vb_top200_breakouts_v2.csv >> data\collect_surge_log.txt 2>&1
if errorlevel 1 (
  echo %date% %time% 못 받은 것이 있어 1분 뒤 다시 시작 >> data\collect_surge_log.txt
  timeout /t 60 /nobreak >nul
  goto again
)
echo %date% %time% 수집 끝 >> data\collect_surge_log.txt
