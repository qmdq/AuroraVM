@echo off
setlocal
if "%~2"=="" exit /b 2
if not exist "%~1\VKCUBE.EXE" exit /b 2
if not exist "%~1\GFXPROBE.EXE" exit /b 2
if not exist "%~2\AVMRSLT.TXT" exit /b 2
set "D3DREAD=%~1\D3DREAD.EXE"
if exist "%~dp0D3DREAD.EXE" set "D3DREAD=%~dp0D3DREAD.EXE"
if not exist "%D3DREAD%" exit /b 2
set "RESULT=%~2\"
set "FAILED=0"
echo STARTED %date% %time% > "%RESULT%START.LOG"

pnputil /enum-devices /class Display /connected > "%RESULT%DISPLAY.LOG" 2>&1
"%~1\VKCUBE.EXE" --c 180 --suppress_popups > "%RESULT%CUBE.LOG" 2>&1
call :record CUBE.EXIT %errorlevel%
"%~1\GFXPROBE.EXE" > "%RESULT%PROBE.LOG" 2>&1
call :record PROBE.EXIT %errorlevel%
"%D3DREAD%" > "%RESULT%D3DREAD.LOG" 2>&1
call :record D3DREAD.EXIT %errorlevel%

"%~1\VKCUBE.EXE" --c 900 --suppress_popups > "%RESULT%CUBE900.LOG" 2>&1
call :record CUBE900.EXIT %errorlevel%
echo DONE %date% %time% > "%RESULT%DONE.LOG"
exit /b %FAILED%

:record
echo %~2 > "%RESULT%%~1"
if not "%~2"=="0" set "FAILED=1"
exit /b 0
