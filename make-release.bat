@echo off
rem Build the installer for TCC-G15 Custom.
rem Usage: make-release.bat   (run from the project root)

setlocal
cd /d "%~dp0"

echo [1/2] Compiling application with PyInstaller...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
pyinstaller --icon=icons/gaugeIcon.ico --add-data "icons/gaugeIcon.png;icons" --add-data "tcc_g15_task.xml;." --hidden-import PySide6 --collect-all winrt -w -y --name tcc-g15 tcc-g15.py || goto :error

echo [2/2] Compiling installer with Inno Setup...
set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe
"%ISCC%" installer-inno-config.iss || goto :error

echo.
echo Done. Installer is in dist-installer\
exit /b 0

:error
echo Failed with error #%errorlevel%.
exit /b %errorlevel%
