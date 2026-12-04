@echo off
rem One-time setup on Windows. Run from this folder by double-clicking.
cd /d "%~dp0"
python -m pip install -r requirements.txt
if not exist secrets.toml copy secrets.example.toml secrets.toml
echo.
echo 1) Open secrets.toml in Notepad and paste your Telegram bot token and chat id.
echo 2) Then press any key to test Telegram and do a dry run.
pause
python run_daily.py --test-telegram
python run_daily.py --dry-run
echo.
echo Creating the scheduled task "Trading Team PM" (Tue-Sat 7:00 AM, after the US close)...
schtasks /Create /SC WEEKLY /D TUE,WED,THU,FRI,SAT /ST 07:00 /TN "Trading Team PM" /TR "\"%~dp0run_daily.bat\"" /F
echo Done. Your PC must be on (or asleep with wake timers) at 7:00 AM.
pause
