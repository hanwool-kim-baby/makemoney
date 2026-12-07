@echo off
REM 매일 장 마감 뒤 자료 쌓기 (조회만, 주문 없음). Windows 작업 스케줄러에서 평일 16:00 실행 (D-073).
REM --rate 5: 같은 키로 다른 수집이 돌고 있어도 호출 한도(초당)를 넘지 않게 천천히.
chcp 65001 >nul
set PYTHONUTF8=1
cd /d %~dp0..
if not exist logs mkdir logs
echo ===== %date% %time% >> logs\daily_archive.log
python -m daytrade.daily_archive --env-file .env.collect --rate 5 >> logs\daily_archive.log 2>&1
