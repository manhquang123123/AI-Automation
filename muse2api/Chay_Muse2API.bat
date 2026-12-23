@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if not exist venv\Scripts\python.exe (
  echo [*] Tao moi truong Python lan dau...
  python -m venv venv || goto :err
  venv\Scripts\python -m pip install -r requirements.txt || goto :err
)
rem Cong mac dinh 18640; Windows giu cong do thi layout.py tu chon cong khac
set PORT=18640
for /f %%p in ('venv\Scripts\python -c "import os,layout;print(layout.choose_port(os.getcwd()))"') do set PORT=%%p

rem Neu tool da chay roi (cong dang mo) thi chi mo trang, khong chay them ban thu hai
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if %errorlevel%==0 (
  echo [*] Tool DANG CHAY san roi. Mo trang tao video...
  start "" http://127.0.0.1:%PORT%/studio
  timeout /t 3 >nul
  exit /b
)

echo [*] Quan tri tai khoan : http://127.0.0.1:%PORT%/admin
echo [*] YouTube Studio    : http://127.0.0.1:%PORT%/studio
echo [*] Tao video hang loat: http://127.0.0.1:%PORT%/batch
echo [*] Key quan tri nam trong file .env (MUSE2API_KEY).
echo [*] DE NGUYEN cua so nay khi dung tool. Dong cua so nay = tat tool.
start "" http://127.0.0.1:%PORT%/studio
venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port %PORT%
pause
exit /b
:err
echo [!] Loi cai dat. Kiem tra Python 3.10+ da cai chua.
pause
