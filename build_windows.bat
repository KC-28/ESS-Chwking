@echo off
setlocal
cd /d "%~dp0"

py -3 -m venv .build-venv
if errorlevel 1 goto failed
call .build-venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto failed
pip install -r requirements.txt pyinstaller pillow
if errorlevel 1 goto failed
python make_icon.py
if errorlevel 1 goto failed

pyinstaller --noconfirm --clean --onefile --windowed --name SMChowkingTeamDesk --icon "static\chowking-logo.ico" --add-data "templates;templates" --add-data "static;static" desktop_launcher.py
if errorlevel 1 goto failed

echo.
echo App built successfully: dist\SMChowkingTeamDesk.exe
echo Install Inno Setup, then open installer.iss and click Compile to create the installer.
pause
exit /b 0

:failed
echo.
echo The build did not finish. Review the message above and try again.
pause
exit /b 1
