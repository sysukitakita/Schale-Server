@echo off

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Please run as administrator
    pause>nul
    exit
)

echo Installing...

certutil -addstore -f "Root" "%USERPROFILE%\.mitmproxy\mitmproxy-ca-cert.cer"
cls

if %errorlevel% equ 0 (
    echo Installed
) else (
    echo Failed to install
)

pause