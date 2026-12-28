@echo off
rem Build plain.exe. Only the person building Plain needs the C compiler.
setlocal
set "PATH=%~dp0..\tools\gcc\w64devkit\bin;%PATH%"
gcc -std=c11 -O2 -Wall -Wextra -Wno-clobbered -municode -static -s -Wl,--stack,67108864 ^
    "%~dp0plain.c" -o "%~dp0plain.exe" -lm -lws2_32 -lshell32
