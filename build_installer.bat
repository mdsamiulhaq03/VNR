@echo off
rem Builds the folder version of VN Reader into dist-new\onedir, smoke-tests it, and (when
rem Inno Setup is installed) wraps it in dist-new\installer\VN-Reader-Setup-<version>.exe.
rem It never touches dist\ (the exe you use): copy over it yourself when you are happy.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3.13 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt || goto :fail

set VER=dev
for /f "delims=" %%v in ('git describe --tags --always 2^>nul') do set VER=%%v

set VNR_ONEDIR=1
.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath dist-new\onedir --workpath build-new\onedir vn_reader.spec || goto :fail

.venv\Scripts\python tools\smoke_test.py "dist-new\onedir\VN Reader\VN Reader.exe" || goto :fail

set ISCC=
where iscc >nul 2>nul && set ISCC=iscc
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set ISCC="%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo.
  echo Folder build OK: %~dp0dist-new\onedir\VN Reader
  echo Inno Setup is not installed, so no installer was made ^(https://jrsoftware.org/isdl.php^).
  exit /b 0
)
%ISCC% /DAppVersion=%VER% installer\vn_reader.iss || goto :fail
echo.
echo Installer: %~dp0dist-new\installer\VN-Reader-Setup-%VER%.exe
exit /b 0
:fail
echo Build failed.
exit /b 1
