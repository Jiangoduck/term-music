@echo off
cd /d "%~dp0"

echo == Installing build dependencies ==
py -3 -m pip install --upgrade pip
py -3 -m pip install -r requirements-windows.txt

echo == Cleaning previous build ==
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist TMPlayer.spec del /q TMPlayer.spec

echo == Building TMPlayer.exe ==
py -3 -m PyInstaller --noconfirm --clean --windowed --name TMPlayer --onedir gui.py --collect-data tzdata

echo.
echo Build finished: dist\TMPlayer\TMPlayer.exe
echo Put mpv.exe (and its DLLs) into dist\TMPlayer\ (or add it to PATH), then run TMPlayer.exe.
pause
