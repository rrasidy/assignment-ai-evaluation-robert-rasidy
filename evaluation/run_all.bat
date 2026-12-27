@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
title Evaluasi IT Helpdesk Assistant

if not exist "system\.env" (
  copy "system\.env.example" "system\.env" >nul
  echo Tempel API key Gemini setelah tanda = pada baris GEMINI_API_KEY, simpan, lalu tutup Notepad.
  start /wait notepad "system\.env"
)

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if not defined PY set "PY=python"

if not exist ".venv\Scripts\python.exe" (
  echo Menyiapkan environment Python, sekali saja...
  %PY% -m venv .venv || "%USERPROFILE%\anaconda3\python.exe" -m venv .venv || goto :gagal
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt -r system\requirements.txt || goto :gagal

".venv\Scripts\python.exe" -u evaluation\scripts\run_all.py %* || goto :gagal
echo.
echo BERES. Hasil mentah ada di evaluation\raw. Jalankan evaluation\scripts\build_report.py untuk memperbarui laporan.
pause
exit /b 0

:gagal
echo.
echo Ada langkah yang gagal. Baca pesan di atas, perbaiki, lalu klik dua kali file ini lagi.
pause
exit /b 1
