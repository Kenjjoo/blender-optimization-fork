@echo off
setlocal
call "%~dp0fork_config.bat"
set "EXE="
for /f "delims=" %%e in ('dir /b /s "%ROOT%\build_windows_*\bin\Release\blender.exe" 2^>nul') do set "EXE=%%e"
if not defined EXE (
  echo No built blender.exe found - run 03_build.bat first.
  pause
  exit /b 1
)
echo ==== Version reported by your build ====
"%EXE%" --version
echo.
echo Starting %EXE%
start "" "%EXE%"
pause
