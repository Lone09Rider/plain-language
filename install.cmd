@echo off
rem Install Plain for the person who runs this. No administrator needed.
rem   install.cmd            copy plain.exe and add it to your PATH
rem   install.cmd /nopath    copy only, leave the PATH alone
setlocal
set "FROM=%~dp0native\plain.exe"
if not exist "%FROM%" set "FROM=%~dp0plain.exe"
if not exist "%FROM%" (
    echo I cannot find plain.exe next to this file.
    exit /b 1
)
if not defined PLAIN_HOME set "PLAIN_HOME=%LOCALAPPDATA%\Programs\Plain"

if not exist "%PLAIN_HOME%" mkdir "%PLAIN_HOME%"
copy /y "%FROM%" "%PLAIN_HOME%\plain.exe" >nul
if errorlevel 1 (
    echo I could not copy plain.exe to %PLAIN_HOME%
    exit /b 1
)
if exist "%~dp0packages\*.plain" (
    if not exist "%PLAIN_HOME%\packages" mkdir "%PLAIN_HOME%\packages"
    copy /y "%~dp0packages\*.plain" "%PLAIN_HOME%\packages\" >nul
)

if /i "%~1"=="/nopath" goto done
powershell -NoProfile -ExecutionPolicy Bypass -Command "$key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true); $old = [string]$key.GetValue('Path', '', 'DoNotExpandEnvironmentNames'); if (($old -split ';') -notcontains $env:PLAIN_HOME) { $key.SetValue('Path', (($old.TrimEnd(';') + ';' + $env:PLAIN_HOME).TrimStart(';')), 'ExpandString'); [Environment]::SetEnvironmentVariable('PLAIN_REFRESH', $null, 'User') }"
if errorlevel 1 (
    echo plain.exe is copied, but I could not add %PLAIN_HOME% to your PATH.
    exit /b 1
)

:done
echo.
echo Plain is installed in %PLAIN_HOME%
echo Open a new Command Prompt window and type:  plain hello.plain
