@echo off
echo [strWeb] Installing dependencies...
pip install -r requirements.txt
pip install pyinstaller

echo [strWeb] Building executable...
pyinstaller --onefile --windowed --icon=icon.ico --name strWeb strWeb.py

echo.
if exist dist\strWeb.exe (
    echo Build succeeded: dist\strWeb.exe
) else (
    echo Build FAILED. Check the output above.
    exit /b 1
)
