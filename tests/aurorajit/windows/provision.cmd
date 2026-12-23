@echo off
setlocal
title AuroraVM - Provision test ESP
if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto failed
if exist S:\ goto failed
set "TARGET="
for %%i in (C D E F G H I J K L M N O P Q R T U V W Y Z) do (
  if exist %%i:\Windows\Panther\unattend.xml if exist %%i:\Windows\explorer.exe (
    vol %%i: | find /i "AuroraWin11" >nul
    if not errorlevel 1 (
      if defined TARGET goto failed
      set "TARGET=%%i"
    )
  )
)
if not defined TARGET goto failed
echo select volume %TARGET% >X:\esp.txt
echo select partition 1 >>X:\esp.txt
echo assign letter=S >>X:\esp.txt
diskpart /s X:\esp.txt
if errorlevel 1 goto failed
vol S: | find /i "AVMBOOT" >nul
if errorlevel 1 goto failed
if exist S:\EFI goto failed
bcdboot %TARGET%:\Windows /s S: /f UEFI /l zh-cn
if errorlevel 1 goto failed
if not exist S:\EFI\Microsoft\Boot\BCD goto failed
if not exist S:\EFI\Boot\bootaa64.efi goto failed
bcdedit /store S:\EFI\Microsoft\Boot\BCD /enum {default}
if errorlevel 1 goto failed
echo AURORA_BCDBOOT_OK
pause
wpeutil shutdown
exit /b
:failed
echo list volume >X:\volumes.txt
diskpart /s X:\volumes.txt
echo AURORA_PROVISION_FAILED
