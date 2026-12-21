@echo off
rem Measures one .blend file twice with FLOW Engine: with the fork's changes on, and with
rem all of them switched off (which behaves like the Blender version the fork is based on).
rem
rem HOW TO USE
rem   1. Put this file and performance_report.py into the FLOW Engine folder, next to
rem      "FLOW Engine.exe" ("blender.exe" up to version 0.1.1).
rem   2. Drag your .blend file onto this file.
rem   3. Blender opens twice, plays the animation for a few seconds each time and closes
rem      by itself. Do not touch it while it plays.
rem   4. Two reports appear in your home folder (C:\Users\<you>\):
rem        blender_perf_report_<version>_FLOW.txt           changes on
rem        blender_perf_report_<version>_FLOW_fork_off.txt  changes off
rem
rem Nothing in the .blend file is changed or saved.
setlocal
if "%~1"=="" (
  echo Drag a .blend file onto this file.
  pause
  exit /b 1
)
set "PROGRAM=%~dp0FLOW Engine.exe"
if not exist "%PROGRAM%" set "PROGRAM=%~dp0blender.exe"
if not exist "%PROGRAM%" (
  echo "FLOW Engine.exe" was not found next to this file. Put this file into the FLOW Engine folder.
  pause
  exit /b 1
)
if not exist "%~dp0performance_report.py" (
  echo performance_report.py was not found next to this file.
  pause
  exit /b 1
)
set "BLENDER_PERF_REPORT_QUIT=1"

echo Run 1 of 2: fork changes ON
set "BLENDER_FORK_DISABLE="
"%PROGRAM%" "%~1" --python "%~dp0performance_report.py"

echo Run 2 of 2: fork changes OFF
set "BLENDER_FORK_DISABLE=all"
"%PROGRAM%" "%~1" --python "%~dp0performance_report.py"

echo.
echo Done. The two reports are in %USERPROFILE%
pause
