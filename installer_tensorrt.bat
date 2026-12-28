@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set "PYEXE="
for %%v in (313 312 314) do if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe" set PYEXE="%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe"
if not defined PYEXE py -3 -c "import sys; sys.exit(sys.version_info<(3,12))" >nul 2>&1 && set "PYEXE=py -3"
if not defined PYEXE (
  echo Python 3.12 ou plus recent introuvable.
  pause
  exit /b 1
)
%PYEXE% installer_tensorrt.py
echo.
pause
