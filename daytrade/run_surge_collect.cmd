@echo off
rem 1-minute bar collection (resumable). Close window to stop, run again to resume.
set PYTHONIOENCODING=utf-8
cd /d D:\workspace\makemoney
:again
.venv\Scripts\python -u -m daytrade.collect_minutes --env-file .env.collect --rate 1.3 --paper-too --oldest-first --days 400 --list daytrade/surge20_list.csv,daytrade/index_minutes.csv,daytrade/vb_top200_breakouts_v2.csv,daytrade/surge_list.csv >> data\collect_surge_log.txt 2>&1
if errorlevel 1 (
  echo %date% %time% retry in 60s >> data\collect_surge_log.txt
  timeout /t 60 /nobreak >nul
  goto again
)
echo %date% %time% done >> data\collect_surge_log.txt
