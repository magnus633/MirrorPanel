@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title MirrorPanel 3.2 - Windows EXE Builder
echo ==========================================
echo MirrorPanel 3.2 - Windows x64 EXE Builder
echo Close any running MirrorPanel before build.
echo ==========================================
py -3.11 -c "import struct; assert struct.calcsize('P')==8" >nul 2>&1
if errorlevel 1 goto fallback
py -3.11 build_windows.py
goto done
:fallback
python -c "import sys,struct; assert sys.version_info[:2]==(3,11) and struct.calcsize('P')==8" >nul 2>&1
if errorlevel 1 goto missing
python build_windows.py
goto done
:missing
echo Python 3.11 64-bit not found. Install Python 3.11 x64, then run again.
pause
exit /b 1
:done
set "RESULT=%ERRORLEVEL%"
echo.
if not "%RESULT%"=="0" echo Build failed. Send the latest log in build_logs.
pause
exit /b %RESULT%
