@echo off
setlocal EnableExtensions EnableDelayedExpansion
title AuroraVM ARM64 offline servicing
if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto failed
set "TARGET="
for %%i in (C D E F G H I J K L M N O P Q R S T U V W Y Z) do (
  if exist %%i:\Windows\Panther\unattend.xml if exist %%i:\Windows\explorer.exe (
    vol %%i: | find /i "AuroraWin11" >nul
    if not errorlevel 1 (
      if defined TARGET goto failed
      set "TARGET=%%i:"
    )
  )
)
if not defined TARGET goto failed
set "LOG=%TARGET%\AuroraSlim"
if exist "%LOG%" goto failed
mkdir "%LOG%" || goto failed
mkdir "%LOG%\Scratch" || goto failed
set "ARGS=/English /Image:%TARGET%\ /ScratchDir:%LOG%\Scratch /LogPath:%LOG%\dism.log"
echo Inspecting the offline ARM64 image %TARGET%
dism %ARGS% /Get-ProvisionedAppxPackages >"%LOG%\before.txt"
if errorlevel 1 (
  type "%LOG%\before.txt"
  goto failed
)
set /a Removed=0,Failed=0
for /f "usebackq tokens=1,* delims=:" %%a in ("%LOG%\before.txt") do (
  if "%%a"=="PackageName " for /f "tokens=1" %%p in ("%%b") do (
    for /f "tokens=1 delims=_" %%n in ("%%p") do call :remove "%%n" "%%p"
  )
)
dism %ARGS% /Get-ProvisionedAppxPackages >"%LOG%\after.txt"
if errorlevel 1 goto failed
if !Removed! equ 0 goto failed
echo AURORA_SLIM_DONE removed=!Removed! failed=!Failed!
echo AURORA_SLIM_DONE removed=!Removed! failed=!Failed! >"%LOG%\result.txt"
echo Press any key to shut down WinPE.
pause >nul
wpeutil shutdown
exit /b

:remove
for %%n in (
  Clipchamp.Clipchamp Microsoft.BingNews Microsoft.BingWeather Microsoft.GamingApp
  Microsoft.GetHelp Microsoft.Getstarted Microsoft.MicrosoftOfficeHub
  Microsoft.MicrosoftSolitaireCollection Microsoft.MicrosoftStickyNotes
  Microsoft.OutlookForWindows Microsoft.PowerAutomateDesktop Microsoft.Todos
  Microsoft.WindowsFeedbackHub Microsoft.WindowsMaps Microsoft.YourPhone
  Microsoft.ZuneMusic Microsoft.ZuneVideo MSTeams
) do if /i "%~1"=="%%n" (
  echo Removing %%n
  dism %ARGS% /Remove-ProvisionedAppxPackage /PackageName:%~2 >>"%LOG%\remove.txt"
  if errorlevel 1 (
    set /a Failed+=1
    echo Failed %%n
  ) else (
    set /a Removed+=1
    echo Removed %%n
  )
)
exit /b

:failed
echo AURORA_SLIM_FAILED
exit /b 1
