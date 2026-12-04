@echo off
rem Called by Windows Task Scheduler every Tue-Sat 7:00 AM (Singapore).
cd /d "%~dp0"
if not exist logs mkdir logs
python run_daily.py >> logs\run.log 2>&1
