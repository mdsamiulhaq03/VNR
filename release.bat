@echo off
rem Make a GitHub release: release.bat v4.1 [--publish] (see tools\release.py)
cd /d "%~dp0"
.venv\Scripts\python.exe tools\release.py %*
