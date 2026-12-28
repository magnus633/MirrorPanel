@echo off
cd /d "%~dp0"
if not exist bin\adb.exe (
  echo ADB tidak ditemukan. Ekstrak ZIP lengkap.
  pause
  exit /b 1
)
if not exist bin\scrcpy.exe (
  echo scrcpy tidak ditemukan. Ekstrak ZIP lengkap.
  pause
  exit /b 1
)
py -3.11 -m PyInstaller --noconfirm --clean MirrorPanel.spec
if errorlevel 1 (
  echo Build gagal. Jika belum tersedia: py -3.11 -m pip install pyinstaller
  pause
  exit /b 1
)
echo Hasil: dist\MirrorPanel_V2.3_RC1.exe
pause
