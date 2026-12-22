@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if exist venv\Scripts\python.exe (set PY=venv\Scripts\python.exe) else (set PY=python)
%PY% tools\make_extension.py
echo.
echo Buoc tiep theo:
echo  - Lan dau: chrome://extensions ^> bat Developer mode ^> Load unpacked ^> chon thu muc tren.
echo  - Da cai roi: vao chrome://extensions bam nut tai lai (mui ten tron) o tien ich Muse2API.
pause
