@echo off
rem Shorts Autopilot по расписанию: обновиться с YouTube и загрузить ролики ближайших дней.
rem Планировщик задач: schtasks /Create /TN "Shorts Autopilot" /SC DAILY /ST 09:00 /TR "\"%CD%\run_autopilot.cmd\""
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=python)
echo ==== %DATE% %TIME% >> autopilot.log
"%PY%" -m autopilot run --yes >> autopilot.log 2>&1
