@echo off
REM 지수 1분봉만 받아 합치기 (KIS가 한 번에 최근 약 100분만 줌). 평일 10:40, 12:20, 14:00 실행 (D-081).
chcp 65001 >nul
set PYTHONUTF8=1
cd /d %~dp0..
if not exist logs mkdir logs
echo ===== %date% %time% >> logs\index_intraday.log
python -m daytrade.daily_archive --env-file .env.collect --rate 3 --index-only >> logs\index_intraday.log 2>&1
