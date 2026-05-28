
@echo off
setlocal

set APP=SmartNeedle
set MAIN=main.py
set PYI=.venv\Scripts\pyinstaller
rem set ICON=--icon assets\icon.ico

call .venv\Scripts\pip install --quiet pyinstaller

%PYI% ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --collect-data customtkinter ^
    --collect-all pymupdf ^
    --hidden-import PIL._tkinter_finder ^
    --name %APP% ^
    --distpath dist\windows ^
    %MAIN% %ICON%

if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

echo.
echo >>> dist\windows\%APP%.exe
