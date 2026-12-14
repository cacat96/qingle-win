@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "C:\Python314\python.exe" (
  "C:\Python314\python.exe" -m app.main
) else (
  python -m app.main
)
if errorlevel 1 pause
