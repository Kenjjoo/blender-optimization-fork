@echo off
setlocal
call "%~dp0fork_config.bat"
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
