@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing. Install Python 3.12 or newer, then run:
  echo py -m venv .venv
  echo .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)
echo Diversity Bridge Awards - LOCAL PREVIEW
echo 1. Open local app and email capture worker
echo 2. Create first organiser - secure interactive setup
echo 3. Run backend tests (synthetic data, includes recovery drill)
echo 4. Run setup checks and show launch blockers
echo 0. Exit
set /p choice="Choose an option: "
if "%choice%"=="1" ".venv\Scripts\python.exe" launch_local.py
if "%choice%"=="2" ".venv\Scripts\python.exe" launch_local.py --setup-admin
if "%choice%"=="3" ".venv\Scripts\python.exe" manage.py test awards.tests -v 2
if "%choice%"=="4" ".venv\Scripts\python.exe" launch_local.py --check
if not "%choice%"=="0" pause
endlocal
