@echo off
cd /d "%~dp0"
py -3.11 -c "import PySide6" 2>nul
if errorlevel 1 (
 echo Memasang PySide6 untuk MirrorPanel V3.2 Preview...
 py -3.11 -m pip install -r requirements.txt
 if errorlevel 1 goto fail
)
py -3.11 v3_explorer.py
if errorlevel 1 goto fail
exit /b
:fail
echo Gagal menjalankan V3. Pastikan Python 3.11 64-bit terpasang.
pause
