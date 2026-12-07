@echo off
REM 매일 장 마감 뒤 자료 쌓기 (조회만, 주문 없음). Windows 작업 스케줄러에서 평일 실행.
chcp 65001 >nul
set PYTHONUTF8=1
cd /d %~dp0..
if not exist logs mkdir logs
python -m daytrade.daily_archive --env-file .env.collect >> logs\daily_archive.log 2>&1
