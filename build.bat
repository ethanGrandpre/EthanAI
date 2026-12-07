@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call setup.bat || exit /b 1
for /f %%i in ('.venv\Scripts\python.exe -c "from ethanai import VERSION; print(VERSION)"') do set "ETHAN_VERSION=%%i"
if not defined ETHAN_VERSION exit /b 1
set "ETHANAI_TEST_DATA=%TEMP%\EthanAI-build-%RANDOM%"
.venv\Scripts\python.exe -m unittest discover -s tests -v || exit /b 1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean EthanAI.spec || exit /b 1
set "QT_QPA_PLATFORM=offscreen"
start "" /wait "dist\EthanAI\EthanAI.exe" --smoke-test || exit /b 1
if not exist release mkdir release
where ISCC.exe >nul 2>nul
if errorlevel 1 (
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "/DMyAppVersion=%ETHAN_VERSION%" EthanAI.iss || exit /b 1
) else (
    ISCC.exe "/DMyAppVersion=%ETHAN_VERSION%" EthanAI.iss || exit /b 1
)
powershell -NoProfile -Command "Compress-Archive -LiteralPath 'dist\EthanAI' -DestinationPath 'release\EthanAI-Portable.zip' -Force; if (-not $?) { exit 1 }; Get-FileHash 'release\EthanAI-Setup.exe','release\EthanAI-Portable.zip' -Algorithm SHA256 | ForEach-Object { '{0}  {1}' -f $_.Hash.ToLowerInvariant(), (Split-Path $_.Path -Leaf) } | Set-Content 'release\SHA256SUMS.txt' -Encoding ascii"
